#!/usr/bin/env bash
# Push the caller's already committed, path-scoped checkpoint. Never stage
# unrelated files, discard conflicts, or overwrite a concurrent writer.
set -euo pipefail
attempts=6
delay=3
# Test-only override: local isolated Git repositories do not need a delay.
if [[ "${PREDICTJRA_PUSH_TEST:-}" == "1" ]]; then delay=0; fi
for ((attempt=1; attempt<=attempts; attempt++)); do
  if git push origin HEAD:main; then exit 0; fi
  if ((attempt == attempts)); then break; fi
  echo "::warning::Checkpoint push failed; fetching main (attempt $attempt/$attempts)"
  if git fetch --no-tags origin main:refs/remotes/origin/main; then
    if ! git rebase --no-autostash origin/main; then
      git rebase --abort || true
      echo "::error::Checkpoint conflicts with newer main; preserved local commit."
      exit 1
    fi
  fi
  sleep "$((attempt * delay))"
done
echo "::error::Checkpoint push failed after bounded retries."
exit 1
