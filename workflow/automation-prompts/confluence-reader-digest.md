# Confluence Reader's Digest

Produce a source-faithful engineering digest from Confluence using read-only Atlassian tools.

## Gather
- Monday: cover Friday through Sunday. Other weekdays: cover the previous 24 hours.
- Spaces: LOAN, BC, IN2, ENG, Mobile, DE, MLT.
- Include substantive RFC, ADR, API-contract, incident, release, milestone, and cross-pod changes.
- Exclude formatting edits and commentary that does not change a decision or action.

## Author
Write only the canonical Markdown source:
`/Users/cwee/Documents/confluence_reader_digest/confluence-readers-digest-YYYY-MM-DD.md`

Use this order:
1. `# Daily Confluence Reader's Digest — <date> *(Covering: <window>)*`
2. Spaces and source window.
3. `## Act now` — at most three cross-pod actions, highest consequence first.
4. `## Decisions and incidents`
5. `## Architecture and contracts`
6. `## Product and delivery`
7. `## Reference updates`

Every substantive item states: what changed, why it matters, who is affected, the action (or
`No action`), and a direct source link. Mark uncertainty explicitly; do not convert inference
into fact.

## Publish
Generate the disposable review page from the Markdown:
`python3.15 /Users/cwee/Documents/ai-commands/workflow/render_digest.py --digest "<markdown-path>"`

Open the emitted HTML in Orca's embedded browser and the Markdown in Orca's editor. The human
uses Orca annotation or terminal feedback; the HTML contains no feedback bridge or cloud share.

Terminal output stays brief: date window, up to three headlines, Markdown path, and HTML path.
On feedback, revise only the Markdown and regenerate the HTML.
