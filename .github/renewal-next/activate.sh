#!/usr/bin/env bash
# One-time retirement of historical, artifact-dependent research rehearsals.
# Never alter the source fingerprint of an already frozen round.
set -euo pipefail
mode="${1:-activate}"
[[ "$mode" == activate || "$mode" == --check ]] || exit 2
base=data/history_cache/continuous_lab
if [[ "$mode" == activate ]]; then
  round="$(jq -er .round "$base/state.json")"
  jq -e --argjson n "$round" '.renewalOperationalReady == true and (.pauseAfterRound == null or .pauseAfterRound >= $n)' scripts/research_maintenance.json >/dev/null || exit 0
  if [[ "$round" -lt 290 || -e "$base/renewal_sessions/$round/plan.json.gz" || -e "$base/rounds/$round/report.json" ]]; then
    echo "Frozen round; defer historical rehearsal retirement"
    exit 0
  fi
fi
git diff --quiet && git diff --cached --quiet
mapfile -t entries <<'EOF'
  0df1c3e0e914fde75d9d9ae2a9d6eec6fb492e3b scripts/renewal_v2_trial.py
  a1c906221384d165d258aa26255372ed19486a1a scripts/renewal_v2_boundary_trial.py
  50e61807bbe119ca8992ee891395ac1cd761c971 scripts/renewal_v2_speed_trial.py
  f089cc58cd3f313b787dbd3f7490c3e968adbcd2 scripts/test_renewal_v2_e2e.py
  f7db809476a7f985997fafec6b8d3611a33bf08b scripts/test_renewal_v2_e2e_dashboard.py
  d3f8bc70250e154743059e92140d694c95d91e60 scripts/test_renewal_v2_e2e_browser.cjs
  d3129b7c7991cbd3de66e779da2f07057194a678 scripts/test_renewal_operational_v2.py
  cf9752e365cf9c39f3e03128a1b307c6e1bc8205 scripts/test_renewal_cutover_diagnosis.py
  e61acac4a962fa0756d39cb4d686edc8b4cfb02a scripts/test_renewal_rule_public_v2.py
  19ed672b31a60cbf61beb869a2cf7223366c13ec scripts/test_renewal_rule_state_v2.py
EOF
files=()
excludes=()
pattern=()
for entry in "${entries[@]}"; do
  read -r sha path <<< "$entry"
  [[ "$(git hash-object "$path")" == "$sha" ]] || { echo "::warning::Historical rehearsal changed: $path; review required"; [[ "$mode" == activate ]] && exit 0; exit 1; }
  files+=("$path")
  excludes+=(":(exclude)$path")
  name="${path##*/}"
  pattern+=("${name%.*}")
done
joined="$(IFS='|'; echo "${pattern[*]}")"
# Conservative last-minute reference check. Archived docs and this staging
# script are deliberately outside the active entrypoint scan.
set +e
matches="$(git grep -n -E "(^|[^[:alnum:]_])($joined)([^[:alnum:]_]|$)" -- scripts .github/workflows .github/pages .github/renewal-speedup assets app.js logic-lab.js index.html logic-lab.html optimize_single_win_d2.py single_win_d2.py test_single_win_d2.py "${excludes[@]}")"
status=$?
set -e
if [[ "$status" != 1 ]]; then
  echo "::warning::Archive review required (reference check status $status)"
  printf '%s\n' "$matches"
  [[ "$mode" == activate ]] && exit 0
  exit 1
fi
if [[ "$mode" == --check ]]; then
  printf 'PASS read-only archive preflight: %s files, no external static references\n' "${#files[@]}"
  exit 0
fi
archive=docs/archived-rehearsals
mkdir -p "$archive"
for path in "${files[@]}"; do
  [[ ! -e "$archive/${path##*/}" ]]
  git mv "$path" "$archive/${path##*/}"
done
git rm .github/renewal-next/activate.sh
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git commit -m "Archive historical three-heat rehearsal entrypoints at research boundary L$round"
bash scripts/push_renewal_transaction.sh plan "$round"
echo "PASS archived ten historical rehearsal files at unfrozen L$round"
