#!/usr/bin/env bash
# Stage 6: independent histogram estimators, never split chronological training.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
base="$(git rev-parse HEAD)"
stage=.github/renewal-fit-next
round="$(python -c 'import json; print(json.load(open("data/history_cache/continuous_lab/state.json"))["round"])')"
if ((round<309)) || [[ -f "data/history_cache/continuous_lab/renewal_sessions/$round/plan.json.gz" ]]; then
  echo "Deferred expanded fit activation: R$round"
  exit 0
fi
if [[ "$(git hash-object scripts/raw_racing_research.py)" != "a536e665448746b16ac22e83e60c5870be57579d" ]]; then
  echo "::warning::Deferred expanded fit activation: source changed"
  exit 0
fi
if ! git diff --quiet || ! git diff --cached --quiet; then exit 0; fi
git fetch --no-tags origin main
[[ "$(git rev-parse FETCH_HEAD)" == "$base" ]] || exit 0
cp "$stage/raw_racing_research.py" scripts/raw_racing_research.py
cp "$stage/test_parallel_expanded_fit.py" scripts/test_parallel_expanded_fit.py
if ! PYTHONPATH=scripts python scripts/test_parallel_expanded_fit.py; then
  git restore -- scripts/raw_racing_research.py
  rm -f scripts/test_parallel_expanded_fit.py
  echo "::warning::Deferred expanded fit activation: exact parity or measured speed gate failed"
  exit 0
fi
git add scripts/raw_racing_research.py scripts/test_parallel_expanded_fit.py
git rm -r "$stage" .github/renewal-next/activate.sh
mkdir -p .github/renewal-next
cp .github/renewal-feature-next/activate.sh .github/renewal-next/activate.sh
git add .github/renewal-next/activate.sh
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git commit -m "Activate verified independent histogram classifier fitting"
if ! git push origin HEAD:main; then
  git reset --hard "$base"
  echo "::warning::Deferred expanded fit activation: main advanced during verification"
  exit 0
fi
echo "Activated concurrent expanded fit before freezing R$round"
