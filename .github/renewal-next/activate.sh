#!/usr/bin/env bash
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
base="$(git rev-parse HEAD)"
stage=.github/renewal-settlement-next
round="$(python -c 'import json; print(json.load(open("data/history_cache/continuous_lab/state.json"))["round"])')"
if ((round<335)) || [[ -f "data/history_cache/continuous_lab/renewal_sessions/$round/plan.json.gz" ]]; then
  echo "Deferred grouped settlement activation: R$round"; exit 0
fi
if [[ "$(git hash-object scripts/core/renewal_worker.py)" != "cfa672d3f48cdb12e26c74ed7d668324a3fb08d4" ]]; then
  echo "::warning::Deferred grouped settlement: worker source changed"; exit 0
fi
if ! git diff --quiet || ! git diff --cached --quiet; then exit 0; fi
git fetch --no-tags origin main
[[ "$(git rev-parse FETCH_HEAD)" == "$base" ]] || exit 0
cp "$stage/renewal_worker.py" scripts/core/renewal_worker.py
cp "$stage/test_grouped_settlement.py" scripts/test_grouped_settlement.py
if ! PYTHONPATH=scripts python scripts/test_grouped_settlement.py; then
  git restore -- scripts/core/renewal_worker.py
  rm -f scripts/test_grouped_settlement.py
  echo "::warning::Deferred grouped settlement: parity or timing gate failed"; exit 0
fi
git add scripts/core/renewal_worker.py scripts/test_grouped_settlement.py
git rm -r "$stage" .github/renewal-next/activate.sh
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git commit -m "Activate exact grouped settlement across rules"
if ! git push origin HEAD:main; then
  git reset --hard "$base"
  echo "::warning::Deferred grouped settlement: main advanced"; exit 0
fi
echo "Activated grouped settlement before freezing R$round"
