#!/usr/bin/env bash
set -euo pipefail

REQUESTED_PR="${1:-}"
if (( $# > 1 )) || [[ $# -eq 1 && ! "$REQUESTED_PR" =~ ^[1-9][0-9]*$ ]]; then
  echo "Usage: ${0##*/} [PR_NUMBER]" >&2
  exit 2
fi

ORCA_CLI="${ORCA_CLI_COMMAND:-orca}"
WT_JSON="$("$ORCA_CLI" worktree current --json)"
WT_PATH="$(jq -er '.result.worktree.path | select(length > 0)' <<< "$WT_JSON")"
PR_NUMBER="$(jq -r '.result.worktree.linkedPR // empty' <<< "$WT_JSON")"
IS_MAIN="$(jq -r '.result.worktree.isMainWorktree' <<< "$WT_JSON")"

delete_merged_pr_branch() {
  local pr_head="$1" pr_url="$2" pr_json="$3"
  local head_ref="refs/heads/$pr_head" tracking_ref="refs/remotes/origin/$pr_head"
  local merged_tip local_tip origin_url remote_tip head_repo_id open_prs
  local origin_repo_id=""

  git check-ref-format "$head_ref"
  merged_tip="$(jq -er '.headRefOid' <<< "$pr_json")"
  local_tip="$(git for-each-ref --format='%(refname) %(objectname)' "$head_ref" |
    awk -v ref="$head_ref" '$1 == ref { print $2 }')"
  if [[ -n "$local_tip" && "$local_tip" != "$merged_tip" ]] &&
    ! git merge-base --is-ancestor "$local_tip" "$merged_tip"; then
    echo "Keeping $pr_head. Git could not verify that all its local commits were in the PR." >&2
    return 1
  fi

  head_repo_id="$(jq -r '.headRepository.id // empty' <<< "$pr_json")"
  if [[ -n "$head_repo_id" ]]; then
    open_prs="$(gh pr list --repo "${pr_url%/pull/*}" --state open --head "$pr_head" --json number,headRepository |
      jq -r --arg repo_id "$head_repo_id" '.[] | select(.headRepository.id == $repo_id) | .number')"
    if [[ -n "$open_prs" ]]; then
      echo "Keeping $pr_head because it is the head of an open PR." >&2
      return 1
    fi
  fi

  origin_url="$(git remote get-url --push --all origin)"
  if [[ "$origin_url" == *$'\n'* ]]; then
    echo "Origin has multiple push URLs. Review its configuration before deleting $pr_head." >&2
    return 1
  fi
  remote_tip="$(git ls-remote --refs -- "$origin_url" "$head_ref" |
    awk -v ref="$head_ref" '$2 == ref { print $1 }')"
  if [[ -n "$remote_tip" ]]; then
    origin_repo_id="$(gh repo view "$origin_url" --json id --jq .id)"
    if [[ "$origin_repo_id" != "$head_repo_id" ]]; then
      echo "The PR head belongs to a different GitHub repository. Cleaning up the local branch."
    elif [[ "$remote_tip" != "$merged_tip" ]]; then
      echo "Keeping $pr_head because its tip on origin differs from the merged PR." >&2
      return 1
    fi
  fi

  if [[ -n "$local_tip" ]]; then
    # Git checks linked worktrees when deleting a branch. Ancestry above also covers squash merges.
    if [[ "$(git show-ref --verify --hash "$head_ref")" != "$local_tip" ]]; then
      echo "Local branch $pr_head changed during cleanup. Review it and rerun the script." >&2
      return 1
    fi
    git branch -D -- "$pr_head"
  fi

  if [[ -n "$remote_tip" && "$origin_repo_id" == "$head_repo_id" ]]; then
    git push --no-follow-tags --recurse-submodules=no --force-with-lease="$head_ref:$merged_tip" origin --delete "$head_ref"
  elif [[ -z "$remote_tip" && "$origin_url" == "$(git remote get-url origin)" ]]; then
    if [[ "$(git show-ref --verify --hash "$tracking_ref" 2>/dev/null || true)" == "$merged_tip" ]]; then
      git update-ref --no-deref -d "$tracking_ref" "$merged_tip"
    fi
  fi
}

cleanup_main_worktree() {
  local branch default_ref default_branch remote_ref remote_tip
  local changes pr_json pr_state pr_head pr_number pr_url=""

  cd "$WT_PATH"
  if ! branch="$(git symbolic-ref --quiet HEAD)"; then
    echo "The main worktree has a detached HEAD. Check out the PR branch before cleanup." >&2
    return 1
  fi
  branch="${branch#refs/heads/}"

  changes="$(git status --porcelain --untracked-files=normal --ignore-submodules=none)"
  if [[ -n "$changes" ]]; then
    echo "The main worktree has uncommitted changes. Save them before cleanup." >&2
    return 1
  fi

  default_ref="$(git ls-remote --symref origin HEAD | awk '$1 == "ref:" && $3 == "HEAD" { print $2 }')"
  if [[ "$default_ref" != refs/heads/* ]]; then
    echo "Could not determine the default branch on origin." >&2
    return 1
  fi
  default_branch="${default_ref#refs/heads/}"
  remote_ref="refs/remotes/origin/$default_branch"

  # Use the checked-out branch to look up the PR, since Orca can retain an older link.
  if [[ "$branch" != "$default_branch" || -n "$REQUESTED_PR" || -n "$PR_NUMBER" ]]; then
    local pr_args=(--json number,state,headRefName,headRefOid,headRepository,url)
    if [[ -n "$REQUESTED_PR" ]]; then
      pr_args+=("$REQUESTED_PR")
    elif [[ "$branch" == "$default_branch" ]]; then
      pr_args+=("$PR_NUMBER")
    fi
    pr_json="$(gh pr view "${pr_args[@]}")"
    pr_number="$(jq -er '.number' <<< "$pr_json")"
    pr_state="$(jq -er '.state' <<< "$pr_json")"
    if [[ "$pr_state" != "MERGED" ]]; then
      echo "PR #$pr_number is $pr_state. Cleanup skipped."
      return 0
    fi
    pr_head="$(jq -er '.headRefName' <<< "$pr_json")"
    if [[ "$branch" != "$default_branch" && "$pr_head" != "$branch" ]]; then
      echo "PR #$pr_number uses $pr_head. Check out that branch before cleanup." >&2
      return 1
    fi
    pr_url="$(jq -er '.url' <<< "$pr_json")"
  fi

  git fetch --no-tags origin "$default_ref:$remote_ref"
  remote_tip="$(git rev-parse --verify "$remote_ref")"
  changes="$(git status --porcelain --untracked-files=normal --ignore-submodules=none)"
  if [[ -n "$changes" || "$(git symbolic-ref --quiet HEAD)" != "refs/heads/$branch" ]]; then
    echo "The main worktree changed during cleanup. Review it and rerun the script." >&2
    return 1
  fi

  if git show-ref --verify --quiet "$default_ref"; then
    if ! git merge-base --is-ancestor "$default_ref" "$remote_tip"; then
      echo "Cannot fast-forward $default_branch to origin/$default_branch. Review its local commits before cleanup." >&2
      return 1
    fi
    if [[ "$branch" != "$default_branch" ]]; then
      git switch --no-guess --no-overwrite-ignore -- "$default_branch"
    fi
    git merge --ff-only --no-overwrite-ignore "$remote_tip"
  else
    git switch --no-overwrite-ignore --track --create "$default_branch" "$remote_ref"
  fi

  echo "Main worktree is up to date on $default_branch."
  if [[ -n "$pr_url" ]]; then
    if [[ "$pr_head" != "$default_branch" ]]; then
      delete_merged_pr_branch "$pr_head" "$pr_url" "$pr_json"
    fi
    "$ORCA_CLI" reference remove "$pr_url" --worktree "path:$WT_PATH" --json >/dev/null
  fi
}

if [[ "$IS_MAIN" == "true" ]]; then
  cleanup_main_worktree
  exit 0
fi

if [[ -n "$REQUESTED_PR" ]]; then
  echo "Run with a PR number from the main worktree." >&2
  exit 2
fi

BRANCH="$(jq -r '.result.worktree.branch | sub("^refs/heads/"; "")' <<< "$WT_JSON")"
REPO_ID="$(jq -r '.result.worktree.repoId' <<< "$WT_JSON")"
MAIN_WT="$("$ORCA_CLI" worktree list --repo "id:$REPO_ID" --json | jq -r '.result.worktrees[] | select(.isMainWorktree == true) | .path')"
cd "$MAIN_WT"

if [[ -n "$PR_NUMBER" && "$PR_NUMBER" != "null" ]]; then
  PR_STATE="$(gh pr view "$PR_NUMBER" --json state --jq .state)"
  if [[ "$PR_STATE" != "MERGED" ]]; then
    echo "PR #$PR_NUMBER is $PR_STATE — not removing worktree."
    exit 0
  fi
else
  echo "No linked PR — proceeding with worktree cleanup."
fi

if [[ -n "$(git -C "$WT_PATH" status --porcelain)" ]]; then
  echo "Worktree has uncommitted changes — aborting."
  exit 1
fi

if ! "$ORCA_CLI" worktree show --worktree "path:$WT_PATH" --json >/dev/null 2>&1; then
  echo "Worktree not found in Orca — already removed?"
  exit 0
fi

"$ORCA_CLI" worktree set --worktree "path:$WT_PATH" --workspace-status completed --json
"$ORCA_CLI" worktree rm --worktree "path:$WT_PATH" --force --json

if git ls-remote --exit-code --heads origin "$BRANCH" >/dev/null 2>&1; then
  git push origin --delete "$BRANCH"
else
  git remote prune origin >/dev/null 2>&1 || true
fi

echo "Removed $WT_PATH"
