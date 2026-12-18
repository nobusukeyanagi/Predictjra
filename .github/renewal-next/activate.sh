#!/usr/bin/env bash
# Atomic, one-time boundary activation: never change a frozen running round.
set -euo pipefail
base=data/history_cache/continuous_lab
stage=.github/renewal-next
n="$(jq -er .round "$base/state.json")"
if [[ "$n" != 376 ]]; then
  echo "R376 rule allocation cutover waiting for verified R375 boundary (current R$n)"
  exit 0
fi
jq -e '.pauseAfterRound==375 and .renewalOperationalReady==true' scripts/research_maintenance.json >/dev/null || { echo "Cutover hold changed; no activation"; exit 0; }
[[ "$(jq -er .round "$base/latest.json")" == 375 ]]
[[ -f "$base/renewal_sessions/375/boundary.json.gz" && ! -e "$base/renewal_sessions/376/plan.json.gz" ]]
while read -r sha file; do
  [[ "$(git hash-object "$file")" == "$sha" ]] || { echo "::error::Staged cutover dependency changed: $file"; exit 1; }
done < "$stage/base-blobs.txt"
[[ ! -e scripts/test_renewal_rule_allocation_cutover.py ]]
cp -r "$stage/files/." .
# Preserve and verify old plans as well as the new R376 and R377 contracts.
python scripts/test_renewal_allocation.py
python scripts/test_renewal_cultivation.py
python scripts/test_renewal_rule_allocation_cutover.py
python scripts/test_renewal_ui.py
python - <<'PY'
import json
from pathlib import Path
p=Path("scripts/research_maintenance.json")
d=json.loads(p.read_text())
assert d["pauseAfterRound"]==375
d["pauseAfterRound"]=None
p.write_text(json.dumps(d,indent=2)+"\n")
PY
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
while read -r sha file; do git add -- "$file"; done < "$stage/base-blobs.txt"
git add -- scripts/test_renewal_rule_allocation_cutover.py scripts/research_maintenance.json
git rm -r "$stage"
git commit -m "R376: activate 1 retained, 5 evolved and 6 exploratory rules"
bash scripts/push_renewal_transaction.sh partial 376
echo "R376 rule bank allocation 1/5/6 activated"
