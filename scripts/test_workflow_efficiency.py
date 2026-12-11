"""Regression checks for semantic publication and workflow recovery."""
from workflow_publication import changed
from pathlib import Path
from copy import deepcopy

old = {"publishedAt":"a","checkpointAt":"b","round":1,
       "rawRacing":{"coverage":{"updatedAt":"a","retry":{"readyRaces":1},"years":{"2022":{"complete":1}},"fingerprint":"x"}}}
new = deepcopy(old)
new["publishedAt"] = "c"
new["checkpointAt"] = "d"
new["rawRacing"]["coverage"]["updatedAt"] = "e"
new["rawRacing"]["coverage"]["retry"]["readyRaces"] = 0
assert not changed(old,new)
new["rawRacing"]["coverage"]["fingerprint"] = "y"
assert changed(old,new)
new = deepcopy(old)
new["round"] = 2
assert changed(old,new)
root = Path(__file__).resolve().parents[1]
for name, cron in (("raw-racing","17,47 * * * *"),("logic-lab","23 */6 * * *")):
    text = (root/".github"/"workflows"/(name+".yml")).read_text()
    assert f"'{cron}'" in text
    assert "failure_streak" in text
    assert "workflow_publication.py" in text
    assert "cache: pip" in text
    assert "actions/cache/restore@v5" in text
    assert "actions/cache/save@v5" in text
print("PASS semantic dashboard publication and bounded recovery contracts")

from raw_acquisition_gate import needs_collection
from datetime import datetime, timezone, timedelta
at = datetime(2026,12,11,1,0,tzinfo=timezone.utc)
coverage = {"inputRevision":"same","missingFields":{"track_condition":2},
            "retry":{"pendingRaces":2,"readyRaces":0,"nextRetryAt":(at+timedelta(minutes=15)).isoformat()}}
assert not needs_collection(coverage,"same",at)
assert needs_collection(coverage,"same",at+timedelta(minutes=15))
assert needs_collection(coverage,"new",at)
assert needs_collection(coverage,None,at)
assert needs_collection({}, "same", at)
coverage["retry"]["readyRaces"] = 1
assert needs_collection(coverage,"same",at)
coverage["retry"] = {"pendingRaces":0,"readyRaces":0,"nextRetryAt":None}
assert needs_collection(coverage,"same",at)
coverage["missingFields"] = {}
assert not needs_collection(coverage,"same",at)
assert needs_collection(coverage,"new",at)
raw_text = (root/".github/workflows/raw-racing.yml").read_text()
assert "python3 scripts/raw_acquisition_gate.py" in raw_text
assert "if: always() && steps.gate.outputs.run == 'true'" in raw_text
assert "30-minute watchdog" in raw_text
print("PASS acquisition gate: cooldown, new data, zero gaps and fail-open behavior")

coverage["conflictingRaces"]=2
assert needs_collection(coverage,"same",at)
print("PASS unresolved conflict gate")

new=deepcopy(old)
new["rawRacing"]["coverage"]["archiveScanRevision"]="a"
new["rawRacing"]["coverage"]["archiveScanVersion"]=1
assert not changed(old,new)
print("PASS acquisition scan metadata does not trigger publication")
