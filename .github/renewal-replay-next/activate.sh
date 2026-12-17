#!/usr/bin/env bash
# Apply source changes only after earlier workflow caches have had time to warm.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
base="$(git rev-parse HEAD)"
stage=.github/renewal-replay-next
round="$(python -c 'import json; print(json.load(open("data/history_cache/continuous_lab/state.json"))["round"])')"
if ((round<305)) || [[ -f "data/history_cache/continuous_lab/renewal_sessions/$round/plan.json.gz" ]]; then
  echo "Deferred annual replay activation: R$round"
  exit 0
fi
if [[ "$(git hash-object "scripts/core/renewal_inference.py")" != "8f99c3d70acc9f6b7c514903d178ab9654922efa" ]]; then echo "::warning::Deferred replay activation: scripts/core/renewal_inference.py changed"; exit 0; fi
if [[ "$(git hash-object "scripts/renewal_operational.py")" != "7b6f944e4db7e21a3e4cd2ed9b9eaa1c841cd3f0" ]]; then echo "::warning::Deferred replay activation: scripts/renewal_operational.py changed"; exit 0; fi
if [[ "$(git hash-object "scripts/raw_racing_research.py")" != "70ef3fa88cb4d27d1fc08a19ec61ae4b03250292" ]]; then echo "::warning::Deferred replay activation: scripts/raw_racing_research.py changed"; exit 0; fi
if ! git diff --quiet || ! git diff --cached --quiet; then exit 0; fi
git fetch --no-tags origin main
[[ "$(git rev-parse FETCH_HEAD)" == "$base" ]] || exit 0
cp "$stage/renewal_inference.py" scripts/core/renewal_inference.py
cp "$stage/renewal_operational.py" scripts/renewal_operational.py
cp "$stage/raw_racing_research.py" scripts/raw_racing_research.py
cp "$stage/test_parallel_annual_replay.py" scripts/test_parallel_annual_replay.py
if ! PYTHONPATH=scripts python scripts/test_parallel_annual_replay.py; then
  git restore -- scripts/core/renewal_inference.py scripts/renewal_operational.py scripts/raw_racing_research.py
  rm -f scripts/test_parallel_annual_replay.py
  echo "::warning::Deferred replay activation: real parity test failed"
  exit 0
fi
git add scripts/core/renewal_inference.py scripts/renewal_operational.py scripts/raw_racing_research.py scripts/test_parallel_annual_replay.py
git rm -r "$stage" .github/renewal-next/activate.sh
mkdir -p .github/renewal-next
cp .github/renewal-fit-next/activate.sh .github/renewal-next/activate.sh
git add .github/renewal-next/activate.sh
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git commit -m "Activate exact annual independent replay and expanded model phase timing"
if ! git push origin HEAD:main; then
  git reset --hard "$base"
  echo "::warning::Deferred replay activation: main advanced during verification"
  exit 0
fi
echo "Activated annual independent replay before freezing R$round"
