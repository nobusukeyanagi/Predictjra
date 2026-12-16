#!/usr/bin/env bash
set -euo pipefail
staged=.github/renewal-speedup/renewal_operational.py
[[ -f "$staged" ]] || exit 0
base=data/history_cache/continuous_lab
round="$(jq -er .round "$base/state.json")"
jq -e --argjson n "$round" '.renewalOperationalReady == true and (.pauseAfterRound == null or .pauseAfterRound >= $n)' scripts/research_maintenance.json >/dev/null || exit 0
[[ "$round" -ge 201 && ! -e "$base/renewal_sessions/$round/plan.json.gz" && ! -e "$base/rounds/$round/report.json" ]] || { echo "Frozen round; defer orchestration upgrade"; exit 0; }
[[ "$(git hash-object scripts/renewal_operational.py)" == "3998c642392ca60fd7e03e93a337d3fe2ad96bd6" ]] || { echo "::warning::Coordinator changed; defer staged upgrade for review"; exit 0; }
python -m py_compile "$staged"
cp "$staged" scripts/renewal_operational.py
git rm "$staged"
git add scripts/renewal_operational.py
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git commit -m "Activate parallel incumbent replay at safe research boundary R$round"
bash scripts/push_renewal_transaction.sh plan "$round"
