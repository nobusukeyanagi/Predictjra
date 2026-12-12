"""Synthetic checks; never make real predictions or promote a live config."""
from theory_lab import evolve,choose,blend,genome,VERSION
from promotion_gate import paired,active_for,effective_date,adoption_status,comparison_incumbent
from tempfile import TemporaryDirectory
from pathlib import Path
from settlement_rules import main_horse
from logic_lab import bucket
rows=[dict(horse_number=i,d3_win_prob=.25-.025*i,d3_top3_prob=.8-.08*i,d3_market_prob=.22-.025*i,
           d3_expected_payout_multiple=3.+i,d3_ev=.6+.1*i,direct_ev=.6+.1*i,distance_strength=.5,surface_dirt=0) for i in range(1,7)]
parents=[{"family":"index","main":"edge","second":.25,"other":0.,"delta":0,"danger":False}]
grid=evolve(1,3,parents)
assert grid==evolve(1,3,parents) and len(grid)==12
for spec in grid:
    p=choose(rows,{1},4,spec)
    assert main_horse(p)==p["axes"][0] and len(set(p["axes"]+p["opponents"]))==4+spec["delta"]
    assert not spec["danger"] or 1 not in p["axes"]+p["opponents"]
assert len(blend({k:rows for k in ("index","components","market")}))==6
def daily(w,t):
    return {**bucket(),"n":40,"win":w,"tri":t,"winStake":4000,"triStake":40000,"winCapped":w,"triCapped":t}
rows=[{"baseline":daily(3000,30000),"candidate":daily(3400,34000)} for _ in range(30)]
assert paired(rows)['intervals']['winROI']['lower']>0
cfg={"events":[{"effectiveDate":"2027-01-01","id":"new","spec":{},"event":"promote"}]}
assert active_for("2026-12-31",cfg)["id"]=="unified-d3-main-v1" and active_for("2027-01-01",cfg)["id"]=="new"
assert effective_date([{"date":"2099-01-01","races":[{}]}])=="2099-01-02"
print("PASS deterministic evolution, joint ticket contract, paired promotion gate, future-only activation")


candidate={"id":"new","spec":{"family":"index"}}
current={"id":"old","spec":None}
empty={"events":[]}
assert adoption_status(candidate,{"passed":True},current,empty,"2026-12-10")=="qualified"
assert adoption_status(candidate,{"passed":False},current,empty,"2026-12-10")=="not_qualified"
assert adoption_status({"id":"new","spec":{"family":"expanded"}},{"passed":True},current,empty,"2026-12-10")=="implementation_pending"
assert adoption_status(candidate,{"passed":True},candidate,empty,"2026-12-10")=="adopted"
assert adoption_status(candidate,{"passed":True},current,{"events":[{"event":"promote","id":"new","effectiveDate":"2026-12-01"}]},"2026-12-10")=="previously_adopted"
assert adoption_status(candidate,{"passed":True},current,{"events":[{"event":"promote","id":"new","effectiveDate":"2027-01-01"}]},"2026-12-10")=="pending"
pending_cfg={"events":[{"event":"promote","id":"scheduled","effectiveDate":"2027-01-01","spec":{"family":"index"}}]}
pending_current=comparison_incumbent(pending_cfg)
assert pending_current["id"]=="scheduled"
assert active_for("2026-12-31",pending_cfg)["id"]=="unified-d3-main-v1"
assert comparison_incumbent(empty)["id"]=="unified-d3-main-v1"
assert adoption_status(candidate,{"passed":False,"checks":{"researchImprovement":True,"checkImprovement":False}},pending_current,pending_cfg,"2026-12-10")=="not_qualified"
assert adoption_status(candidate,{"passed":False,"checks":{"researchImprovement":None,"checkImprovement":False}},pending_current,pending_cfg,"2026-12-10")=="not_qualified"
assert adoption_status(candidate,{"passed":False,"checks":{"researchImprovement":None,"checkImprovement":True}},pending_current,pending_cfg,"2026-12-10")=="comparison_pending"
assert adoption_status(candidate,{"passed":True,"checks":{"researchImprovement":True,"checkImprovement":True}},pending_current,pending_cfg,"2026-12-10")=="pending"
assert adoption_status(pending_current,{"passed":False},pending_current,pending_cfg,"2026-12-10")=="pending"
print("PASS historical-only promotion, implementation guard and rollback protection")

# Strict improvement in both period scores; no annual-majority or ROI floor.
from promotion_gate import historical_gate
from unittest.mock import patch
from build_lab_dashboard import total_score,totals
from types import SimpleNamespace
def perf(win,tri=None):
    tri=win if tri is None else tri
    return {"n":1,"win":win*10,"tri":tri*10,"winStake":1000,"triStake":1000,
            "winCapped":win*10,"triCapped":tri*10}
base={str(y):perf(80) for y in (2022,2023,2024,2025,2026)}
def theory(key,values):
    return {"id":key,"yearly":{y:perf(*v) if isinstance(v,tuple) else perf(v) for y,v in zip(base,values)}}
candidate=theory("new",[90,90,90,85,85])
incumbent=theory("old",[85,85,85,82,82])
report={"developmentYears":[2022,2023,2024],"checkYears":[2025,2026],"ranked":[candidate],"controls":{"old":incumbent}}
with patch("promotion_gate.lab",return_value=SimpleNamespace(round_dir=lambda report:None)),patch("build_lab_dashboard.baselines",return_value={y:totals(v) for y,v in base.items()}):
    def gate(c,who="old"):return historical_gate(c,report,{"id":who})
    result=gate(candidate)
    assert result["passed"] and result["policy"]=="period-score-v7"
    assert set(result["checks"])=={"researchImprovement","checkImprovement"}
    assert gate(theory("boundary",[80,90,90,85,85]))["passed"]
    # One strong year may offset weaker years in either period.
    assert gate(theory("one-research-year",[120,80,80,90,90]))["passed"]
    assert gate(theory("one-check-year",[120,120,120,120,82]))["passed"]
    assert gate(theory("below-majority-both",[120,80,80,100,80]))["passed"]
    assert not gate(theory("both-check-years",[80,80,80,90,90]))["passed"]
    assert not gate(theory("check-only",[85,85,85,100,100]))["passed"]
    assert gate(theory("mixed",[(80,100),(100,80),85,90,90]))["passed"]
    assert gate(theory("low-win",[(79,120),90,90,90,90]))["passed"]
    assert gate(theory("low-tri",[(120,79),90,90,90,90]))["passed"]
    assert gate(theory("mixed-tickets",[(100,85),(100,85),(100,85),(100,100),(100,100)]))["passed"]
    assert not gate(candidate,"missing")["passed"]
    assert gate(candidate,"unified-d3-main-v1")["incumbentScore"]==80
    assert not gate(incumbent)["checks"]["checkImprovement"]
    assert not gate(theory("research-only",[120,120,120,80,80]))["checks"]["checkImprovement"]
    assert not gate(theory("check-tie",[120,120,120,82,82]))["passed"]
    assert gate(theory("check-only",[80,80,80,85,85]))["checks"]["checkImprovement"]
    assert not gate(theory("incomplete",[90,90]))["passed"]
    assert result["researchScore"]==90 and result["incumbentResearchScore"]==85
    assert gate(theory("research-tie",[85,85,85,90,90]))["checks"]["researchImprovement"] is False
    weak=gate(theory("research-majority-only",[86,86,60,90,90]))
    assert not weak["checks"]["researchImprovement"] and not weak["passed"]
print("PASS two strict period-score adoption conditions, missing comparator and equality guards")

assert total_score({"yearly":{"2022":{"winStake":100,"triStake":200,"winROI":80,"triROI":120}}})==100
assert total_score({"yearly":{"2022":{"winStake":100,"triStake":200,"winROI":80,"triROI":120},"2023":{"winStake":300,"triStake":200,"winROI":100,"triROI":80}}})==97.5
print("PASS absolute arithmetic mean and stake-weighted period totals")

# Adoption and rollback retries preserve the original event IDs and schedule.
import promotion_gate as gate
from copy import deepcopy
with TemporaryDirectory() as tmp:
    path=Path(tmp)/"production.json"
    with patch.object(gate,"CONFIG",path),patch.object(gate,"today",return_value="2026-12-10"):
        cfg={"version":gate.VERSION,"events":[]}
        previous=deepcopy(gate.LEGACY)
        chosen={"id":"fixture","spec":{"family":"index"},"codeDigest":"fixture"}
        a=gate.new_event(cfg,chosen,previous,[],"promote",{"round":1})
        assert gate.new_event(cfg,chosen,previous,[],"promote",{"round":1})==a
        assert len(cfg["events"])==1
        assert gate.active_for("2026-12-10",cfg)["id"]==previous["id"]
        assert gate.active_for("2026-12-11",cfg)["id"]==chosen["id"]
        with patch.object(gate,"today",return_value="2026-12-11"):
            rollback=gate.new_event(cfg,previous,a,[],"rollback",{"eventId":a["eventId"]})
            assert gate.new_event(cfg,previous,a,[],"rollback",{"eventId":a["eventId"]})==rollback
        assert len(cfg["events"])==2
        assert gate.active_for("2026-12-12",cfg)["id"]==previous["id"]
        assert gate.load(path)==cfg
print("PASS idempotent adoption and rollback event persistence")

# Dependency provenance guards file contents without rewriting any production state.
import hashlib
with TemporaryDirectory() as tmp:
    root=Path(tmp)
    p=root/"dependency.py";p.write_text("original")
    manifest={"files":{"dependency.py":hashlib.sha256(p.read_bytes()).hexdigest()}}
    with patch.object(gate,"ROOT",root):
        gate.verify_runtime_manifest(manifest)
        p.write_text("changed")
        try:gate.verify_runtime_manifest(manifest)
        except RuntimeError:pass
        else:raise AssertionError("Changed adopted dependency accepted")
print("PASS adopted dependency content guard")


# Run the actual post-adoption monitor with a complete racing-date block.
# Performance monitoring is observational, even for very large losses.
from datetime import date, timedelta
with TemporaryDirectory() as tmp:
    folder = Path(tmp)
    with patch.object(gate, "GATE", folder), patch.object(gate, "CONFIG", folder/"production.json"), patch.object(gate, "today", return_value="2026-12-01"):
        cfg = {"version": gate.VERSION, "events": []}
        previous = deepcopy(gate.LEGACY)
        selected = {"id": "monitor-fixture", "spec": {"family": "index"}, "codeDigest": "fixture"}
        event = gate.new_event(cfg, selected, previous, [], "promote", {"round": 1})
        days = []
        old_pick = {"axes": [1,2], "opponents": [3]}
        new_pick = {"axes": [4,5], "opponents": [6]}
        for i in range(gate.MONITOR_DATES):
            day = (date(2026,12,2)+timedelta(days=i)).isoformat()
            races = []
            for j in range((gate.MONITOR_MIN_RACES+gate.MONITOR_DATES-1)//gate.MONITOR_DATES):
                races.append({"raceId": f"{day}-{j}", "status": "miss", "prediction": deepcopy(new_pick),
                    "result": {"places": [[1],[2],[3]], "winPayouts": [{"horses":[1],"payout":300}],
                               "trifectas": [{"horses":[1,2,3],"payout":1800}]},
                    "modelMeta": {"labProduction": {"eventId":event["eventId"], "previousPrediction":deepcopy(old_pick)}}})
            days.append({"date":day,"races":races})
        saved = deepcopy(days)
        with patch.object(gate, "today", return_value=days[-1]["date"]):
            incomplete = gate.monitor(cfg, days[:-1])
            assert incomplete["dates"] == gate.MONITOR_DATES-1 and len(cfg["events"]) == 1
            damaged = deepcopy(days)
            damaged[-1]["races"][0]["modelMeta"]["labProduction"]["eventId"] = "wrong"
            assert gate.monitor(cfg, damaged)["dates"] == gate.MONITOR_DATES-1
            summary = gate.monitor(cfg, days)
            assert summary["monitorOnly"] and summary["degradationDetected"] and summary["races"] >= gate.MONITOR_MIN_RACES
            assert all(v["upper"] < 0 for v in summary["intervals"].values())
            assert "rolledBack" not in summary and len(cfg["events"]) == 1
            assert gate.active_for(days[-1]["date"], cfg)["id"] == selected["id"]
            assert gate.active_for("2027-01-01", cfg)["id"] == selected["id"]
            with patch.object(gate,"new_event",side_effect=AssertionError("Monitor attempted a theory change")):
                assert gate.monitor(cfg, days) == summary
                gate.write(folder/"monitor.json",{**summary,"monitorOnly":False,"rolledBack":True})
                assert gate.monitor(cfg,days)==summary
            assert len(cfg["events"]) == 1
            assert gate.load(folder/"production.json") == cfg and days == saved
print("PASS observational degradation monitoring without automatic rollback")

# Newly adopted inference must reject mismatched numerical dependencies or Python.
from core.research_runtime import identity
from copy import deepcopy
actual=identity(gate.ROOT)
manifest={"version":2,"files":{},"runtime":deepcopy(actual)}
gate.verify_runtime_manifest(manifest)
manifest["runtime"]["packages"]["numpy"]="different-version"
try:gate.verify_runtime_manifest(manifest)
except RuntimeError:pass
else:raise AssertionError("Changed numerical dependency accepted")
manifest["runtime"]=deepcopy(actual);manifest["runtime"]["python"]="different-python"
try:gate.verify_runtime_manifest(manifest)
except RuntimeError:pass
else:raise AssertionError("Changed Python accepted")
print("PASS adopted numerical dependency and Python runtime guards")


# Expanded candidates require complete exact prediction evidence before
# qualification. A failed preflight must never append or persist an event.
candidate={"id":"index-ready","spec":{"family":"expanded"},"yearly":{"2026":{"n":2}},
           "predictionFingerprints":{"2026":{"races":2,"sha256":"a"*64}}}
assert adoption_status(candidate,{"passed":True},current,empty,"2026-12-10")=="qualified"
with TemporaryDirectory() as tmp:
    path=Path(tmp)/"production.json"
    cfg={"version":gate.VERSION,"events":[]}
    def fail(event):raise ValueError("projection mismatch")
    with patch.object(gate,"CONFIG",path):
        try:gate.new_event(cfg,candidate,gate.LEGACY,[],"promote",{"round":166},preflight=fail)
        except ValueError:pass
        else:raise AssertionError("Failed preflight accepted")
        assert not path.exists() and cfg["events"]==[]
print("PASS index evidence qualification and failed preflight does not register adoption")
