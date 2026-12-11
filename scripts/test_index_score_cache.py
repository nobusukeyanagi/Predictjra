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
