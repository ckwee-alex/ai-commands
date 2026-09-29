#!/usr/bin/env bash
#
# Prints LITELLM_VIRTUAL_KEY for models.json's apiKey "!command" resolution.
#
# Pi runs this once per request to resolve the credential and discards the
# output — the key is read from litellm.env here, not from Pi's own process
# environment, so it no longer appears in `pi_environment()`'s output and is
# not passively inherited by every subprocess Pi's `bash` tool spawns during
# unsandboxed plan/write sessions.
#
# This does not stop a deliberate read: pi-plan/pi-write give the model a real
# shell under the same OS user, so a prompt-injected command can still `cat`
# litellm.env or invoke this script directly and exfiltrate the result.
# pi-review is exposed the same way even without bash, via its own `read` tool
# (no path sandbox in Pi). That residual risk is inherent to running Pi
# unsandboxed and is why the wizard insists on a least-privilege virtual key —
# this script only removes the passive/accidental leak, not deliberate
# exfiltration. Details: pi-commands/README.md.
set -euo pipefail

env_file="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/litellm.env"
set -a
# shellcheck disable=SC1090
source "$env_file"
set +a
printf '%s' "$LITELLM_VIRTUAL_KEY"
