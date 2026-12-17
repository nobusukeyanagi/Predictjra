#!/usr/bin/env bash
# Stage workflow-only changes without disturbing an already frozen round.
set -euo pipefail
root="$(git rev-parse --show-toplevel)"
cd "$root"
base="$(git rev-parse HEAD)"
wf=.github/workflows/renewal-operational.yml
stage=.github/renewal-next
round="$(python -c 'import json; print(json.load(open("data/history_cache/continuous_lab/state.json"))["round"])')"
if [[ -f "data/history_cache/continuous_lab/renewal_sessions/$round/plan.json.gz" ]]; then
  echo "Deferred incumbent-cache activation: R$round already frozen"
  exit 0
fi
if [[ "$(git hash-object "$wf")" != "99f10850e5e190b9c0c78a830c299c4c142a0434" ]]; then
  echo "::warning::Deferred incumbent-cache activation: workflow changed"
  exit 0
fi
if ! git diff --quiet || ! git diff --cached --quiet; then
  echo "::warning::Deferred incumbent-cache activation: tracked changes present"
  exit 0
fi
git fetch --no-tags origin main
if [[ "$(git rev-parse FETCH_HEAD)" != "$base" ]]; then
  echo "Deferred incumbent-cache activation: main advanced"
  exit 0
fi
if ! python .github/renewal-speedup/control_cache.py self-test; then
  echo "::warning::Deferred incumbent-cache activation: self-test failed"
  exit 0
fi
cp "$stage/renewal-operational.yml" "$wf"
git add "$wf"
git rm "$stage/activate.sh" "$stage/renewal-operational.yml"
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git commit -m "Activate verified incumbent cache at unfrozen research boundary"
if ! git push origin HEAD:main; then
  git reset --hard "$base"
  echo "::warning::Deferred incumbent-cache activation: concurrent change"
  exit 0
fi
echo "Activated incumbent-cache workflow before freezing R$round"
