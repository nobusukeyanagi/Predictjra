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
for name, cron in (("raw-racing","17 20 * * 0"),):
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
assert "next live acquisition or weekly watchdog" in raw_text
print("PASS acquisition gate: cooldown, new data, zero gaps and fail-open behavior")

coverage["conflictingRaces"]=2
assert needs_collection(coverage,"same",at)
print("PASS unresolved conflict gate")

new=deepcopy(old)
new["rawRacing"]["coverage"]["archiveScanRevision"]="a"
new["rawRacing"]["coverage"]["archiveScanVersion"]=1
assert not changed(old,new)
print("PASS acquisition scan metadata does not trigger publication")


# Shared HTTP transport preserves the original source-specific request contract.
from core.http_io import fetch_bytes, fetch_html, fetch_public_json
from core.schema_versions import DASHBOARD_VERSION, PRODUCTION_REPLAY_VERSION
from unittest.mock import Mock
from io import BytesIO
from email.message import Message
class Response(BytesIO):
    def __init__(self, body, charset=None):
        super().__init__(body)
        self.headers=Message()
        if charset:self.headers["Content-Type"]="text/html; charset="+charset

url="https://example.invalid/fixture"
opener=Mock(return_value=Response("競馬".encode("cp932"),"cp932"))
assert fetch_html(url,timeout=8,limit=3_000_000,opener=opener)=="競馬"
req=opener.call_args.args[0]
assert req.full_url==url and req.get_header("User-agent")=="Mozilla/5.0"
assert opener.call_args.kwargs["timeout"]==8
opener=Mock(return_value=Response(b"abcdef"))
assert fetch_bytes(url,timeout=5,limit=3,opener=opener)==(b"abc",None)
opener=Mock(return_value=Response(b'{"version":1}'))
assert fetch_public_json(url,timeout=20,opener=opener)=={"version":DASHBOARD_VERSION}
assert opener.call_args.args[0].get_header("Cache-control")=="no-cache"
assert opener.call_args.args[0].get_header("User-agent")=="Predictjra-Actions"
try:fetch_html(url,timeout=8,limit=10,opener=Mock(side_effect=TimeoutError("fixture")))
except TimeoutError:pass
else:raise AssertionError("Transport failure swallowed")
assert PRODUCTION_REPLAY_VERSION=="public-replay-v1"
print("PASS shared HTTP transport, charset, bounded read and failure propagation")

research_text=(root/".github/workflows/renewal-operational.yml").read_text()
assert "max-parallel: 15" in research_text and "fail-fast: false" in research_text
assert "renewal_operational.py worker" in research_text and "renewal_operational.py finish" in research_text
assert "needs.prepare.outputs.checkpoint" in research_text
assert "push_renewal_transaction.sh" in research_text
print("PASS independent matrix tasks, isolated artifacts and coordinator-only checkpoint writes")
