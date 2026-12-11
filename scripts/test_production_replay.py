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


# End-to-end temporary replay workspace. Inference is a deterministic fixture;
# settlement, frozen-report verification, manifest, publication and rollback
# use the real code. No repository data or production event is modified.
import shutil
import subprocess
import continuous_lab as lab
with TemporaryDirectory() as tmp:
    root = Path(tmp)
    source = root/"data/races.json"
    index = root/"data/history_years/index.json"
    config = root/"data/history_cache/continuous_lab/promotion/production.json"
    cache = root/"data/history_cache/production_replay"
    manifest_path = cache/"manifest.json"
    output = root/"public"
    fixture = deepcopy(before)
    fixture["status"] = "miss"
    source_days = [{"date":"2026-01-01","races":[fixture]}]
    new_picks = {fixture["raceId"]:deepcopy(projected["prediction"])}
    candidate_total = bucket()
    add(candidate_total,new_picks[fixture["raceId"]],fixture["result"])
    commit = "a"*40
    spec = {"family":"index"}
    report_path = root/"data/history_cache/continuous_lab/rounds/1/report.json"
    report = {"sourceCommit":commit,"ranked":[{"id":"integration-fixture","spec":spec,"yearly":{"2026":candidate_total}}]}
    write(source,{"days":source_days})
    write(index,{"years":[]})
    write(report_path,report)
    original_bytes = source.read_bytes()
    cfg = {"version":gate.VERSION,"events":[]}
    with patch.multiple(replay_module, ROOT=root, CACHE=cache, CONFIG=config, MANIFEST=manifest_path), patch.object(gate,"CONFIG",config), patch.object(gate,"today",return_value="2026-01-01"), patch.object(gate,"digest",return_value="fixture"), patch.object(lab,"read_year",return_value=source_days), patch.object(replay_module.subprocess,"check_output",return_value=commit+"\n"):
        event = gate.new_event(cfg,{"id":"integration-fixture","spec":spec,"codeDigest":"fixture"},gate.LEGACY,source_days,"promote",{"round":1,"sourceCommit":commit})
        with patch.object(replay_module,"replay",return_value=new_picks):
            assert replay_module.needed()
            replay_module.prepare()
            adopted_manifest = replay_module.load(manifest_path)
            assert adopted_manifest["researchVerification"] and not replay_module.needed()
            shutil.copytree(root/"data",output/"data")
            replay_module.publish(output)
            actual = replay_module.load(output/"data/races.json")["days"][0]["races"][0]
            assert actual["prediction"] == new_picks[fixture["raceId"]] and actual["result"] == fixture["result"]
            assert actual["winReturn"] == 500 and actual["payout"] == 6000
            assert source.read_bytes() == original_bytes
            # A corrupt checkpoint must block publication, not silently fall back.
            group = replay_module.group_for_manifest(adopted_manifest,"live")
            good = group.read_bytes()
            group.write_text('{"signature":"wrong"}')
            try:replay_module.publish(output)
            except ValueError:pass
            else:raise AssertionError("Corrupt replay was published")
            replay_module.prepare()
            assert group.read_bytes() == good
            # An inconsistent frozen research report must stop reconstruction
            # and retain the prior completed manifest.
            wrong = deepcopy(report)
            wrong["ranked"][0]["yearly"]["2026"]["win"] += 1
            write(report_path,wrong)
            previous_manifest = manifest_path.read_bytes()
            try:replay_module.prepare()
            except ValueError:pass
            else:raise AssertionError("Research mismatch accepted")
            assert manifest_path.read_bytes() == previous_manifest
            write(report_path,report)
        with patch.object(gate,"today",return_value="2026-01-02"):
            gate.new_event(cfg,gate.LEGACY,event,source_days,"rollback",{"eventId":event["eventId"]})
        # R0 replay uses actual baseline inference, not the fixture above.
        replay_module.prepare()
        rollback_manifest = replay_module.load(manifest_path)
        assert rollback_manifest["id"] == gate.LEGACY["id"]
        assert rollback_manifest["snapshotId"] != adopted_manifest["snapshotId"]
        assert replay_module.load_snapshot(adopted_manifest["snapshotId"]) == adopted_manifest
        shutil.copyfile(source,output/"data/races.json")
        replay_module.publish(output)
        restored = replay_module.load(output/"data/races.json")["days"][0]["races"][0]
        assert restored["prediction"] == fixture["prediction"]
        assert restored["result"] == fixture["result"] and source.read_bytes() == original_bytes
print("PASS isolated adoption/replay/publication/rollback integration and corruption recovery")

# Identical settlement is insufficient: the exact ordered selection must match.
from core.prediction_fingerprint import PredictionFingerprint
from production_replay import verify_prediction_fingerprint
race=deepcopy(before)
race["prediction"]={"axes":[1,2],"opponents":[3,4],"excluded":[5]}
days=[{"date":"2026-01-01","races":[race]}]
picks={race["raceId"]:race["prediction"]}
fingerprint=PredictionFingerprint()
fingerprint.add(days[0]["date"],race["raceId"],picks[race["raceId"]])
assert verify_prediction_fingerprint(days,picks,fingerprint.value())==fingerprint.value()
different=deepcopy(picks)
different[race["raceId"]]["opponents"].reverse()
from settlement_rules import amounts
assert amounts(picks[race["raceId"]],race["result"])==amounts(different[race["raceId"]],race["result"])
try:verify_prediction_fingerprint(days,different,fingerprint.value())
except ValueError:pass
else:raise AssertionError("Different prediction with equal payoff accepted")
print("PASS ordered per-race prediction evidence rejects same-settlement mismatch")


# Index trial output is external, uses a single stream across group boundaries,
# and cannot alter either canonical source or production manifest.
with TemporaryDirectory() as temp:
    base_path=Path(temp)
    root=base_path/"repo"
    source_a=root/"data/history_years/2025-12.json"
    source_b=root/"data/races.json"
    first=deepcopy(before);first["raceId"]="earlier";first["status"]="hit"
    second=deepcopy(before);second["raceId"]="later";second["status"]="hit"
    pending=deepcopy(second);pending["raceId"]="pending";pending.pop("result");pending["status"]="pending"
    write(source_a,{"days":[{"date":"2025-12-28","races":[first]}]})
    write(source_b,{"days":[{"date":"2026-01-04","races":[second]},{"date":"2026-01-05","races":[pending]}]})
    source={"2025":[source_a],"live":[source_b]}
    event={"id":"index-trial","eventId":"e"*16,"spec":{"family":"expanded"},"codeDigest":"fixture","runtimeManifest":{"version":2}}
    expected_picks={r["raceId"]:r["prediction"] for r in (first,second,pending)}
    before_bytes={p:p.read_bytes() for p in (source_a,source_b)}
    with patch.multiple(replay_module,ROOT=root,MANIFEST=root/"production-manifest.json"),patch("promotion_gate.digest",return_value="fixture"),patch("promotion_gate.verify_runtime_manifest"),patch("core.frozen_raw_days.reader",return_value=lambda d:{}),patch("index_shadow.replay_projection",return_value=expected_picks) as infer:
        out=base_path/"trial"
        result=replay_module.prepare_index_trial(event,source,"a"*40,out)
        assert result["trialOnly"] and result["races"]==3
        assert infer.call_count==1 and [d["date"] for d in infer.call_args.args[1]]==["2025-12-28","2026-01-04","2026-01-05"]
        assert not replay_module.MANIFEST.exists()
        assert all(p.read_bytes()==data for p,data in before_bytes.items())
        projected_data=replay_module.load(out/"data/races.json")
        assert projected_data["days"][0]["races"][0]["result"]==second["result"]
        assert not projected_data["days"][1]["races"][0].get("result")
        try:replay_module.prepare_index_trial(event,source,"a"*40,root/"trial")
        except ValueError:pass
        else:raise AssertionError("In-repository trial accepted")
print("PASS isolated multi-group index trial projection and source immutability")


# Index production prepare/publish uses a single chronological stream, not
# independent groups. Exercise actual manifest and immutable snapshot logic.
with TemporaryDirectory() as temp:
    root=Path(temp)
    source=root/"data/races.json"
    index=root/"data/history_years/index.json"
    config=root/"production.json"
    cache=root/"replay"
    manifest_path=cache/"manifest.json"
    output=root/"public"
    fixture=deepcopy(before);fixture["status"]="hit"
    write(source,{"days":[{"date":"2026-01-01","races":[fixture]}]})
    write(index,{"years":[]})
    event={"id":"index-fixture","eventId":"f"*16,"spec":{"family":"expanded"},"event":"promote","runtimeManifest":{"version":2},"codeDigest":"fixture"}
    cfg={"events":[event]};write(config,cfg)
    original=source.read_bytes()
    picks={fixture["raceId"]:fixture["prediction"]}
    def signatures(source,event,raw_commit=None):return replay_module.signatures(source)
    with patch.multiple(replay_module,ROOT=root,CACHE=cache,CONFIG=config,MANIFEST=manifest_path),patch("core.adopted_runtime.current",return_value=True),patch("core.adopted_runtime.replay",return_value=picks) as infer,patch.object(replay_module,"verify_adoption",return_value={"identity":"evidence","years":{"2026":{}}}),patch.object(replay_module,"replay_signatures",side_effect=signatures),patch.object(replay_module.subprocess,"check_output",return_value="a"*40+"\n"):
        assert replay_module.needed()
        trial=replay_module.prepare([event],activate=False)
        assert trial["researchVerification"]=="evidence" and not manifest_path.exists()
        replay_module.prepare()
        m=replay_module.load(manifest_path)
        shutil.copytree(root/"data",output/"data")
        replay_module.publish(output)
        assert replay_module.load(output/"data/races.json")["days"][0]["races"][0]["prediction"]==fixture["prediction"]
        assert not replay_module.needed() and source.read_bytes()==original
        old_manifest=manifest_path.read_bytes()
        group=replay_module.group_for_manifest(m,"live");group.write_text("{}")
        try:replay_module.publish(output)
        except (ValueError,KeyError):pass
        else:raise AssertionError("Damaged group published")
        replay_module.prepare()
        assert manifest_path.read_bytes()==old_manifest
print("PASS index manifest preflight, publication and corrupt-group recovery")
