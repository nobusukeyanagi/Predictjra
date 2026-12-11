"""Validate public projection without altering original results or predictions."""
from copy import deepcopy
from production_replay import apply_prediction,aggregate,baseline
r={"raceId":"202601010101","prediction":{"axes":[1,2],"opponents":[3],"excluded":[4]},
   "danger":[4],"modelMeta":{"indexDetail":{"horses":[{"no":n} for n in range(1,6)]}},
   "result":{"places":[[4],[2],[3]],"winPayouts":[{"horses":[4],"payout":500}],
             "trifectas":[{"horses":[4,2,3],"payout":6000}]}}
before=deepcopy(r);projected=deepcopy(r)
m={"id":"abc","eventId":"event","theoryNumber":"R123-01"}
apply_prediction(projected,{"axes":[4,2],"opponents":[3],"excluded":[1]},m)
assert r==before and projected["result"]==r["result"]
assert projected["winMain"]==4 and projected["winReturn"]==500 and projected["payout"]==6000
assert projected["modelMeta"]["indexDetail"]["prediction"]==projected["prediction"]
assert projected["modelMeta"]["labReplay"]["reconstructed"]
assert aggregate([{"races":[projected]}])[0]["winRecovery"]==500
assert aggregate([{"races":[projected]}])[0]["triRecovery"]==1000
r["modelMeta"]["labProduction"]={"originalPrediction":before["prediction"]}
assert baseline(r)==before["prediction"]
print("PASS immutable public reconstruction and consistent settlement")

# Compare exact research totals, including payout and stake, on frozen inputs.
from production_replay import verify_research_totals,prediction_digest
from logic_lab import bucket,add
days=[{"date":"2026-01-01","races":[before]}]
picks={before["raceId"]:before["prediction"]}
expected=bucket();add(expected,before["prediction"],before["result"])
assert verify_research_totals(days,picks,expected)==expected
try:verify_research_totals(days,picks,{**expected,"win":expected["win"]+100})
except ValueError:pass
else:raise AssertionError("Research mismatch accepted")
assert prediction_digest(picks)==prediction_digest(deepcopy(picks))
assert prediction_digest(picks)!=prediction_digest({before["raceId"]:projected["prediction"]})
print("PASS exact research settlement comparison and prediction digest")

# Future observation records are immutable predictions, not reconstructed picks.
from promotion_gate import record_forward_observations
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch
import promotion_gate as gate
with TemporaryDirectory() as tmp:
    with patch.object(gate,"GATE",Path(tmp)),patch.object(gate,"today",return_value="2026-01-01"):
        future=deepcopy(before);future.pop("result")
        old=deepcopy(future);old["raceId"]="past"
        record_forward_observations([{"date":"2026-01-02","races":[future]},{"date":"2026-01-01","races":[old]}])
        path=Path(tmp)/"forward_observations.json"
        observed=gate.load(path)["races"]
        assert set(observed)=={future["raceId"]}
        original=deepcopy(observed[future["raceId"]]["prediction"])
        future["prediction"]=projected["prediction"];future["result"]=before["result"];future["status"]="hit"
        record_forward_observations([{"date":"2026-01-02","races":[future]}])
        updated=gate.load(path)["races"][future["raceId"]]
        assert updated["prediction"]==original and updated["settlement"]==expected
print("PASS independent future observation and immutable original prediction")

# A malformed or partially overwritten checkpoint cannot be reused.
from production_replay import read_verified_group,write,VERSION
with TemporaryDirectory() as tmp:
    p=Path(tmp)/"group.json"
    assert read_verified_group(p,"sig",set(picks)) is None
    p.write_text("{")
    assert read_verified_group(p,"sig",set(picks)) is None
    payload={"version":VERSION,"signature":"sig","predictions":picks,"predictionDigest":prediction_digest(picks)}
    write(p,payload)
    assert read_verified_group(p,"sig",set(picks))==picks
    assert read_verified_group(p,"changed",set(picks)) is None
    write(p,{**payload,"predictions":{}})
    assert read_verified_group(p,"sig",set(picks)) is None
    write(p,{**payload,"predictionDigest":"incorrect"})
    assert read_verified_group(p,"sig",set(picks)) is None
print("PASS incomplete, corrupt and stale reconstruction checkpoint rejection")

# Two replay versions remain independently addressable after newer inputs arrive.
import production_replay as replay_module
with TemporaryDirectory() as tmp:
    with patch.object(replay_module,"CACHE",Path(tmp)):
        eid="a"*16
        signature="b"*64
        first_digest=prediction_digest(picks)
        first_path=replay_module.snapshot_group_path(eid,"live",signature,first_digest)
        write(first_path,{"version":VERSION,"signature":signature,"predictions":picks,"predictionDigest":first_digest})
        first=replay_module.archive_manifest({"eventId":eid,"signatures":{"live":signature},"predictionDigests":{"live":first_digest}})
        second_picks={before["raceId"]:projected["prediction"]}
        second_digest=prediction_digest(second_picks)
        second_path=replay_module.snapshot_group_path(eid,"live",signature,second_digest)
        write(second_path,{"version":VERSION,"signature":signature,"predictions":second_picks,"predictionDigest":second_digest})
        second=replay_module.archive_manifest({"eventId":eid,"signatures":{"live":signature},"predictionDigests":{"live":second_digest}})
        assert first["snapshotId"]!=second["snapshotId"]
        assert replay_module.load_snapshot(first["snapshotId"])==first
        assert replay_module.group_for_manifest(first,"live")==first_path
        assert replay_module.group_for_manifest(second,"live")==second_path
        assert read_verified_group(first_path,signature,set(picks))==picks
        assert read_verified_group(second_path,signature,set(second_picks))==second_picks
print("PASS immutable reconstruction snapshots and historical manifest lookup")
