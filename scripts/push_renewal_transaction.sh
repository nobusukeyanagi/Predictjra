#!/usr/bin/env bash
# Retry only when all transaction dependencies are unchanged. Normal data
# acquisition can proceed concurrently with a rejected/nonadopted round.
set -euo pipefail
mode="${1:?plan or final or partial}"
round="${2:?round}"
[[ "$round" =~ ^[0-9]+$ ]] && ((round>=201))
base="data/history_cache/continuous_lab"
protected=(scripts requirements.txt .github/workflows/renewal-operational.yml "$base/state.json" "$base/latest.json" "$base/promotion" "$base/rounds/$round" "$base/renewal_sessions/$round")
# These explicit UI-only test files are not execution inputs. Everything
# else under scripts (including maintenance switches) remains protected.
ui_tests=(':(exclude)scripts/test_browser.cjs' ':(exclude)scripts/test_current_ui.py' ':(exclude)scripts/test_renewal_ui.py' ':(exclude)scripts/test_public_rounds.py')
if [[ "$mode" == final ]] && ! git diff --quiet HEAD^ HEAD -- "$base/promotion/production.json"; then
  # Adoption preflight used all projection inputs and the effective date.
  protected+=(data/races.json data/history_years data/history_cache/raw_racing data/history_cache/research_extension data/history_cache/race_grades)
fi
for attempt in 1 2 3 4 5 6; do
  if git push origin HEAD:main; then exit 0; fi
  git fetch --no-tags origin main
  remote="$(git rev-parse FETCH_HEAD)"
  if ! git diff --quiet HEAD^ "$remote" -- "${protected[@]}" "${ui_tests[@]}"; then
    git diff --name-only HEAD^ "$remote" -- "${protected[@]}" "${ui_tests[@]}"
    echo "::error::Renewal dependencies changed; retry from verified checkpoints."
    exit 1
  fi
  git rebase --no-autostash "$remote" || { git rebase --abort || true; exit 1; }
  sleep "$attempt"
done
exit 1
