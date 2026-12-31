#!/usr/bin/env bash
# Wait until GitHub's workflow runs for a commit have finished, then say whether
# they passed. Publish images calls this before it gives an image any name, so
# a commit that failed a test or a security scan is never published.
#
# Usage: wait_for_runs.sh <full commit> <release_tags.py check> [its options]
#
# The check is asked once a minute. It answers 0 (passed), 3 (not finished yet)
# or anything else (refused, with the reason). Runs still going after 150
# minutes are a refusal too. Needs GH_TOKEN with `actions: read`.
set -euo pipefail

commit="$1"
shift

listing="${RUNNER_TEMP:?}/commit-runs.json"
deadline=$(( $(date +%s) + 150 * 60 ))
while true; do
  gh api "repos/${GITHUB_REPOSITORY:?}/actions/runs?head_sha=${commit}&per_page=100" \
    > "$listing"
  # "Not finished yet" is exit 3, which must not end this script.
  code=0
  python3 scripts/release/release_tags.py "$@" \
    --sha "$commit" --runs "$listing" || code=$?
  if [ "$code" -ne 3 ]; then exit "$code"; fi
  if [ "$(date +%s)" -ge "$deadline" ]; then
    echo "::error::The runs had not finished after 150 minutes"
    exit 1
  fi
  sleep 60
done
