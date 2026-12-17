#!/usr/bin/env bash
set -euo pipefail
if [[ -f .github/renewal-next/activate.sh ]]; then bash .github/renewal-next/activate.sh; fi
staged=.github/renewal-speedup/renewal_operational.py
[[ -f "$staged" ]] || exit 0
base=data/history_cache/continuous_lab
round="$(jq -er .round "$base/state.json")"
jq -e --argjson n "$round" '.renewalOperationalReady == true and (.pauseAfterRound == null or .pauseAfterRound >= $n)' scripts/research_maintenance.json >/dev/null || exit 0
[[ "$round" -ge 201 && ! -e "$base/renewal_sessions/$round/plan.json.gz" && ! -e "$base/rounds/$round/report.json" ]] || { echo "Frozen round; defer orchestration upgrade"; exit 0; }
[[ "$(git hash-object scripts/renewal_operational.py)" == "3998c642392ca60fd7e03e93a337d3fe2ad96bd6" ]] || { echo "::warning::Coordinator changed; defer staged upgrade for review"; exit 0; }
session=.github/renewal-speedup/renewal_session.py
envelope=.github/renewal-speedup/renewal_envelope.py
[[ "$(git hash-object scripts/core/renewal_session.py)" == "4ed11f10149cab1ceb784fd68130bea7ad7e7362" && "$(git hash-object scripts/core/renewal_envelope.py)" == "7f5aa6fddd23ea1ce9a4ddbb96020e83f00cfcd8" ]] || { echo "::warning::Session or envelope changed; defer staged upgrade for review"; exit 0; }
python -m py_compile "$staged" "$session" "$envelope"
cp "$staged" scripts/renewal_operational.py
cp "$session" scripts/core/renewal_session.py
cp "$envelope" scripts/core/renewal_envelope.py
# Run regression against the actual staged runtime before publishing it.
python scripts/test_renewal_parallel_control.py
python scripts/test_renewal_session.py
python scripts/test_renewal_boundary.py
git rm "$staged" "$session" "$envelope"
git add scripts/renewal_operational.py scripts/core/renewal_session.py scripts/core/renewal_envelope.py
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git commit -m "Activate parallel incumbent replay and checkpoint IO optimization at safe research boundary R$round"
bash scripts/push_renewal_transaction.sh plan "$round"
