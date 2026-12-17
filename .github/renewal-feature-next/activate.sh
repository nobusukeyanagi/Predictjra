#!/usr/bin/env bash
# Stage 7: reuse race-level historical statistics without changing inputs.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
base="$(git rev-parse HEAD)"
stage=.github/renewal-feature-next
round="$(python -c 'import json; print(json.load(open("data/history_cache/continuous_lab/state.json"))["round"])')"
if ((round<331)) || [[ -f "data/history_cache/continuous_lab/renewal_sessions/$round/plan.json.gz" ]]; then
  echo "Deferred feature activation: R$round"
  exit 0
fi
if [[ "$(git hash-object scripts/index_research.py)" != "505a6de4e8d9da2207dfb65497b63654d3836d2b" ]]; then
  echo "::warning::Deferred feature activation: source changed"
  exit 0
fi
if ! git diff --quiet || ! git diff --cached --quiet; then exit 0; fi
git fetch --no-tags origin main
[[ "$(git rev-parse FETCH_HEAD)" == "$base" ]] || exit 0
cp "$stage/index_research.py" scripts/index_research.py
cp "$stage/test_feature_reuse.py" scripts/test_feature_reuse.py
if ! PYTHONPATH=scripts python scripts/test_feature_reuse.py; then
  git restore -- scripts/index_research.py
  rm -f scripts/test_feature_reuse.py
  echo "::warning::Deferred feature activation: exact parity or measured speed gate failed"
  exit 0
fi
git add scripts/index_research.py scripts/test_feature_reuse.py
git rm -r "$stage" .github/renewal-next/activate.sh
mkdir -p .github/renewal-next
cp .github/renewal-settlement-next/activate.sh .github/renewal-next/activate.sh
git add .github/renewal-next/activate.sh
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git commit -m "Activate verified race-level historical feature reuse"
if ! git push origin HEAD:main; then
  git reset --hard "$base"
  echo "::warning::Deferred feature activation: main advanced during verification"
  exit 0
fi
echo "Activated feature reuse before freezing R$round"
