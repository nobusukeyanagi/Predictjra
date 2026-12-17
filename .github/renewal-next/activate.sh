#!/usr/bin/env bash
set -euo pipefail
folder=.github/renewal-next
[[ -f "$folder/backend.json" && -f "$folder/ui.json" && -f "$folder/extra.json" ]] || exit 0
git fetch --no-tags origin main
git merge --ff-only FETCH_HEAD
base=data/history_cache/continuous_lab
round="$(jq -er .round "$base/state.json")"
(( round >= 290 )) || { echo "Allocation waits for L289"; exit 0; }
[[ ! -e "$base/renewal_sessions/$round/plan.json.gz" && ! -e "$base/rounds/$round/report.json" ]] || { echo "Frozen L$round; defer allocation"; exit 0; }
[[ -f "$base/renewal_sessions/$((round-1))/boundary.json.gz" && -f "$base/rounds/$((round-1))/report.json" ]] || { echo "::error::Previous verified round missing"; exit 1; }
jq -e --argjson n "$round" '.renewalOperationalReady == true and (.pauseAfterRound == null or .pauseAfterRound >= $n)' scripts/research_maintenance.json >/dev/null || exit 0
python "$folder/activate.py"
node --check logic-lab.js
node --check scripts/test_browser.cjs
python scripts/test_renewal_allocation.py
python scripts/test_renewal_single_lineage.py
python scripts/test_renewal_boundary.py
python scripts/test_renewal_ui.py
PYTHONPATH=scripts python -S .github/pages/test_theory_matrix.py
git add scripts/core/renewal_generation.py scripts/core/renewal_rule_policy.py scripts/core/renewal_rule_round_v2.py scripts/core/renewal_operational_v2.py scripts/core/renewal_rule_state_v2.py scripts/core/renewal_report.py scripts/renewal_operational.py scripts/core/renewal_rule_public_v2.py scripts/build_lab_dashboard.py scripts/core/renewal_allocation.py scripts/test_renewal_allocation.py scripts/research_maintenance.json logic-lab.js logic-lab.html logic-lab.css scripts/test_browser.cjs scripts/test_renewal_ui.py scripts/test_public_rounds.py .github/pages/test_theory_matrix.py
git rm -r "$folder"
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git commit -m "Activate variable model cultivation and ranked rule allocation at L$round"
bash scripts/push_renewal_transaction.sh plan "$round"
