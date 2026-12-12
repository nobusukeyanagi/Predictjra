"""Fitted index model: fresh and reused scores give the exact same settlements."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from datetime import date,timedelta
from core.index_score_cache import cache_key,load_scores,save_scores
import raw_racing_research as raw

days={}
for i in range(5):
    day=(date(2022,1,1)+timedelta(days=i)).isoformat()
    days[day]=[]
    for j in range(20):
        winner=(i+j)%5+1
        others=[n for n in range(1,6) if n!=winner]
        days[day].append({"raceId":f"{i}-{j}","horseCount":5,"horseFrames":{str(n):n for n in range(1,6)},
             "prediction":{"axes":[1,2],"opponents":[3],"excluded":[]},
             "result":{"places":[[winner],[others[0]],[others[1]]],
                       "winPayouts":[{"horses":[winner],"payout":300}],
                       "trifectas":[{"horses":[winner,*others[:2]],"payout":1200}]},
             "modelMeta":{"indexDetail":{"raceConditions":{"surface":"芝","distanceM":1600},
                          "horses":[{"no":n,"name":f"horse-{n}","total":70+n} for n in range(1,6)]}}})
config={**raw.configuration(2),"source":"raw","refit":1,"iterations":2,"window":300,"leaves":4}
policies=[{"edge":0.,"place":0.,"delta":0},{"edge":.7,"place":.35,"delta":1}]
expected=[(day,r["raceId"],[h["no"] for h in hs]) for day,r,hs in raw.eligible_races(days)]
with TemporaryDirectory() as tmp,patch.object(raw,"MIN_TRAIN_ROWS",100),patch.dict("os.environ",{"GITHUB_OUTPUT":""}):
    cache={"directory":Path(tmp),"rawIdentity":"raw-input","runtime":{"code":"fixture"}}
    fresh=raw.evaluate_config(config,policies,days=days,read_day=lambda d:{})
    saved=raw.evaluate_config(config,policies,days=days,read_day=lambda d:{},score_cache=cache)
    assert fresh==saved
    key=cache_key(days,config,cache["rawIdentity"],cache["runtime"],100)
    rows=load_scores(cache["directory"],key,expected)
    assert rows and any(r["probabilities"] is not None for r in rows)
    assert any(r["probabilities"] is None for r in rows)
    with patch.object(raw,"walk_forward_index_scores",side_effect=AssertionError("cache hit retrained")):
        assert raw.evaluate_config(config,policies,days=days,read_day=lambda d:{},score_cache=cache)==fresh
        # Changed selection policy must reuse the same fitted scores, not old ROI.
        changed=[{**policies[0],"delta":2}]
        actual=raw.evaluate_config(config,changed,days=days,read_day=lambda d:{},score_cache=cache)
    assert actual==raw.evaluate_config(config,changed,days=days,read_day=lambda d:{})
    assert cache_key(days,{**config,"minWinRatio":.99},"raw-input",cache["runtime"],100)==key
    assert cache_key(days,{**config,"refit":2},"raw-input",cache["runtime"],100)!=key
    assert cache_key(days,config,"raw-corrected",cache["runtime"],100)!=key
    assert load_scores(cache["directory"],key,expected[::-1]) is None
    rows[0]["result"]={"places":[[1]]}
    assert not save_scores(cache["directory"],key,rows,expected)
    (cache["directory"]/(key+".json.gz")).write_bytes(b"corrupt")
    assert load_scores(cache["directory"],key,expected) is None
    assert raw.evaluate_config(config,policies,days=days,read_day=lambda d:{},score_cache=cache)==fresh
print("PASS fitted index cache parity, new policies, raw/model invalidation and corruption recovery")

# Unused genes may share learned scores, but real model parameters must not.
cfg={**config,"source":"raw"}
a=cache_key(days,cfg,"raw-input",{"code":"fixture"},100)
assert cache_key(days,{**cfg,"index":{"unused":123}},"raw-input",{"code":"fixture"},100)==a
assert cache_key(days,{**cfg,"featureMode":next(v for v in ("all","form","speed") if v!=cfg["featureMode"])},"raw-input",{"code":"fixture"},100)!=a
print("PASS effective model cache identity")


# Compare truly fitted historical selection with pending-day shadow inference.
# The pending date's raw result must never be queried.
from index_shadow import predict_day
target=sorted(days)[-1]
observed={}
def sink(i,day,rid,pick):
    if i==0 and day==target:observed[rid]=deepcopy(pick)
with patch.object(raw,"MIN_TRAIN_ROWS",100):
    raw.evaluate_config(config,policies,days=days,read_day=lambda day:{},prediction_sink=sink)
    before=deepcopy(days)
    def earlier(day):
        assert day<target
        return {}
    spec={"family":"expanded","config":config,"policy":policies[0]}
    pending=deepcopy(days[target])
    for race in pending:race.pop("result")
    prior={d:r for d,r in days.items() if d<target}
    assert predict_day(spec,prior,target,pending,earlier)==observed
    assert predict_day(spec,prior,target,days[target],earlier)==observed
    assert days==before
    try:predict_day(spec,days,target,pending,earlier)
    except ValueError:pass
    else:raise AssertionError("Same-day training accepted")
print("PASS fitted index pending-day parity without target results or same-day raw input")


# Full-period replay is chronological, preserves source races, and has
# identical per-race choices to research, including cold-start races.
from index_shadow import replay_completed
all_observed={}
def observe_all(i,day,rid,pick):
    if i==0:all_observed[rid]=deepcopy(pick)
with patch.object(raw,"MIN_TRAIN_ROWS",100):
    raw.evaluate_config(config,policies,days=days,read_day=lambda day:{},prediction_sink=observe_all)
    unchanged=deepcopy(days)
    assert replay_completed(spec,days,lambda day:{})==all_observed
    assert days==unchanged
    for invalid in (dict(reversed(list(days.items()))),{**days,target:pending}):
        try:replay_completed(spec,invalid,lambda day:{})
        except ValueError:pass
        else:raise AssertionError("Invalid full-period replay accepted")
print("PASS full-period chronological index reconstruction and complete coverage")


# The adoption verification gate must replay index history across years in
# one pass and reject tampered annual totals or ordered prediction identities.
import production_replay as projection
import continuous_lab as lab
from core.prediction_fingerprint import PredictionFingerprint
from logic_lab import bucket as empty_bucket
from unittest.mock import patch
cross={}
for i,(_,races) in enumerate(days.items()):
    day=(date(2022,12,29)+timedelta(days=i)).isoformat()
    cross[day]=deepcopy(races)
annual={y:[{"date":d,"races":races} for d,races in cross.items() if d.startswith(str(y))] for y in (2022,2023)}
fingerprints={str(y):PredictionFingerprint() for y in annual}
def track(i,day,rid,pick):
    if i==0:fingerprints[day[:4]].add(day,rid,pick)
with patch.object(raw,"MIN_TRAIN_ROWS",100):
    result=raw.evaluate_config(config,[policies[0]],days=cross,read_day=lambda day:{},prediction_sink=track)[0]
    expected={y:v["raw_probability"] for y,v in result["years"].items()}
    evidence={y:f.value() for y,f in fingerprints.items()}
    with TemporaryDirectory() as temp:
        root=Path(temp)
        commit="a"*40;raw_commit="b"*40
        path=root/"data/history_cache/continuous_lab/rounds/166/report.json"
        report={"sourceCommit":commit,"rawCommit":raw_commit,"researchManifest":{"version":2},
                "ranked":[{"id":"index-fixture","spec":spec,"yearly":expected,"predictionFingerprints":evidence}]}
        projection.write(path,report)
        event={"id":"index-fixture","event":"promote","eventId":"c"*16,"spec":spec,
               "reason":{"round":166,"sourceCommit":commit}}
        with patch.multiple(projection,ROOT=root,CACHE=root/"cache"),patch.object(lab,"read_year",side_effect=lambda commit,year:annual[year]),patch("core.frozen_raw_days.reader",return_value=lambda d:{}) as read,patch("promotion_gate.digest",return_value="fixture"):
            verified=projection.verify_adoption(event,[event])
            assert verified["rawCommit"]==raw_commit and verified["predictionFingerprints"]==evidence
            assert verified["years"]=={y:{k:v[k] for k in empty_bucket()} for y,v in expected.items()}
            assert read.call_count==1
            assert projection.verify_adoption(event,[event])==verified and read.call_count==1
            damaged=deepcopy(verified);damaged["years"]["2022"]["win"]+=1
            projection.write(root/"cache"/event["eventId"]/"research-verification.json",damaged)
            assert projection.verify_adoption(event,[event])==verified and read.call_count==2
            wrong=deepcopy(report)
            wrong["ranked"][0]["predictionFingerprints"]["2023"]["sha256"]="0"*64
            projection.write(path,wrong)
            try:projection.verify_adoption(event,[event])
            except ValueError:pass
            else:raise AssertionError("Wrong index prediction fingerprint accepted")
            assert projection.load(root/"cache"/event["eventId"]/"research-verification.json")==verified
            wrong=deepcopy(report);wrong.pop("rawCommit")
            projection.write(path,wrong)
            try:projection.verify_adoption(event,[event])
            except ValueError:pass
            else:raise AssertionError("Missing raw source accepted")
print("PASS index adoption evidence across year boundaries, corrupt cache recovery and mismatch rejection")


# Public-format projection: partial days (even if some outcomes are present)
# never train, load raw outcomes or advance the refit clock.
from index_shadow import replay_projection
project_days=[]
ordered=sorted(days)
for day in ordered:
    rows=deepcopy(days[day])
    for r in rows:r["status"]="hit"
    project_days.append({"date":day,"races":rows})
# First three days completed; fourth partial; last pending.
project_days[-2]["races"][0].pop("result")
project_days[-2]["races"][0]["status"]="pending"
for r in project_days[-1]["races"]:r.pop("result");r["status"]="pending"
complete={d["date"]:d["races"] for d in project_days[:-2]}
def read_complete(day):
    assert day in complete,("Pending raw accessed",day)
    return {}
with patch.object(raw,"MIN_TRAIN_ROWS",100):
    original=deepcopy(project_days)
    projected=replay_projection(spec,project_days,read_complete)
    for d in project_days[-2:]:
        expected=predict_day(spec,complete,d["date"],d["races"],read_complete)
        assert {rid:projected[rid] for rid in expected}==expected
    assert project_days==original
    assert len(projected)==sum(len(d["races"]) for d in project_days)
    # Altering partial-day outcomes cannot alter any later prediction.
    changed=deepcopy(project_days)
    changed[-2]["races"][1]["result"]={"places":[[5],[4],[3]]}
    assert replay_projection(spec,changed,read_complete)==projected
print("PASS full chronological projection with partial and pending days excluded from learning")


# A prepared live scorer can be reused for every card, with no refit or raw
# acquisition after the target boundary. Use the actual promotion apply path
# with a synthetic event, without registering an event in production.
from index_shadow import prepare_live_scorer
import promotion_gate as gate
target=project_days[-1]["date"]
prior=complete
with patch.object(raw,"MIN_TRAIN_ROWS",100):
    expected=predict_day(spec,prior,target,project_days[-1]["races"],read_complete)
    scorer=prepare_live_scorer(spec,prior,target,read_complete)
    event={"id":"index-trial","eventId":"e"*16,"codeDigest":"fixture","spec":spec}
    ctx=(event,gate.LEGACY,{"index":{event["id"]:scorer},"selection":None})
    for original in project_days[-1]["races"]:
        race=deepcopy(original)
        assert scorer(race)==expected[race["raceId"]]
        gate.apply_live(race,target,ctx)
        assert race["prediction"]==expected[race["raceId"]]
        assert race["modelMeta"]["labProduction"]["originalPrediction"]==original["prediction"]
        assert race["modelMeta"]["labProduction"]["previousPrediction"]==original["prediction"]
        assert race["winMain"]==race["prediction"]["axes"][0]
        assert not race.get("result")
        before=deepcopy(race);gate.apply_live(race,target,ctx);assert before==race
print("PASS prepared index live scorer and actual live application parity")

# New race-class models keep chronological reconstruction identical; target
# result rows must never be needed to obtain a pre-race class.
class_days=deepcopy(days)
for day,races in class_days.items():
    for j,race in enumerate(races):race["raceGrade"]=("未","1勝","2勝","GI")[j%4]
for mode in ("current","transition"):
    cfg={**config,"raceClassMode":mode}
    observations={}
    def observe_class(i,day,rid,pick):
        if i==0 and day==target:observations[rid]=deepcopy(pick)
    def read_class(day):
        assert day<target
        return {}
    with patch.object(raw,"MIN_TRAIN_ROWS",100):
        raw.evaluate_config(cfg,policies,days=class_days,read_day=lambda d:{},prediction_sink=observe_class)
        trial={"family":"expanded","config":cfg,"policy":policies[0]}
        prior={d:r for d,r in class_days.items() if d<target}
        assert predict_day(trial,prior,target,class_days[target],read_class)==observations
    assert cache_key(class_days,cfg,"grade-A",{"code":"fixture"},100)!=cache_key(class_days,cfg,"grade-B",{"code":"fixture"},100)
print("PASS pre-race class research/replay parity and grade cache identity")
