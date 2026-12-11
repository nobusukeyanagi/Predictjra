from integrated_research import add_candidates,evolve_config,advance_expanded
from raw_racing_research import configuration
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path
import continuous_lab as lab
plan={"specs":{},"sourceCommit":"frozen"}
parent=configuration(109)
entry={"spec":{"family":"expanded","config":parent,"policy":{"edge":0.,"place":0.,"delta":0}},"score":90}
parents={"index-evolve":[entry],"index-explore":[entry]}
add_candidates(plan,{"round":109},"raw-frozen",lambda *args:{},parents=parents)
assert plan["rawCommit"]=="raw-frozen" and plan["researchMode"]=="integrated-v3"
assert len(plan["specs"])==48
for category in ("index-evolve","index-explore"):
    keys=[k for k in plan["specs"] if plan["categories"][k]==category]
    assert len(keys)==24
    assert len({lab.sha(plan["specs"][k]["config"]) for k in keys})==3
evolved=[s["config"] for k,s in plan["specs"].items() if plan["categories"][k]=="index-evolve"]
assert all(any(c[k]!=parent[k] for k in ("window","refit","leaves","iterations","regularization")) for c in evolved)
assert list(plan["origins"].values()).count("fresh")==8
assert evolve_config(parent,42)==evolve_config(parent,42)
second={"specs":{}}
add_candidates(second,{"round":110},"raw-frozen",lambda *args:{},parents=parents,seen=plan["specs"])
assert not set(second["specs"])&set(plan["specs"])
assert list(second["origins"].values()).count("fresh")==16
with TemporaryDirectory() as tmp:
    path=Path(tmp)
    def fake(cfg,policies,**kwargs):return [{"years":{"2022":{"ok":True}}} for _ in policies]
    with patch("raw_racing_research.evaluate_config",side_effect=fake) as mock:
        for n in range(6):
            assert advance_expanded({"years":[2022]},plan,lambda *a:[],path,path,max_groups=1)==(n==5)
            assert len(lab.load(path/"expanded.json")["records"])==8*(n+1)
        assert advance_expanded({"years":[2022]},plan,lambda *a:[],path,path,max_groups=1)
        assert mock.call_count==6
print("PASS four-lineage index design, alternating fresh quota and per-model durable checkpoint")

# Raw and recalculated feature boundaries: target odds/results and scratches
# must not affect feature vectors, and future/same-day histories are rejected.
from copy import deepcopy
import math
import random
import numpy as np
import raw_racing_research as raw
import index_research as ix
target_day="2026-12-06"
race={"raceId":"202605010101","horseCount":4,"horseFrames":{"1":1},
      "modelMeta":{"indexDetail":{"raceConditions":{"surface":"芝","distanceM":1600},
      "horses":[{"no":i,"name":f"馬{i}","total":70+i} for i in range(1,5)]}}}
horses=race["modelMeta"]["indexDetail"]["horses"]
changed=deepcopy(race)
changed["result"]={"places":[[4],[3],[2]],"winPayouts":[{"horses":[4],"payout":99900}]}
changed["modelMeta"]["nonStarters"]=[1]
changed["winOdds"]={"1":1.1}
cfg=ix.settings(random.Random(10))
np.testing.assert_allclose(raw.features(target_day,race,horses[0],{}),
                           raw.features(target_day,changed,horses[0],{}),equal_nan=True)
np.testing.assert_allclose(ix.recalculate(target_day,race,horses,{},cfg,raw.raw.name),
                           ix.recalculate(target_day,changed,horses,{},cfg,raw.raw.name),equal_nan=True)
for date in (target_day,"2026-12-07"):
    history={raw.raw.name(horses[0]["name"]):[{"date":date,"horse_id":"fixture"}]}
    for call in (lambda:raw.features(target_day,race,horses[0],history),
                 lambda:ix.recalculate(target_day,race,horses,history,cfg,raw.raw.name)):
        try:call()
        except AssertionError:pass
        else:raise AssertionError("Same-day/future history accepted")
try:raw.evaluate_config({},[],days={"2026-12-07":[],"2026-12-06":[]})
except ValueError:pass
else:raise AssertionError("Out-of-order research dates accepted")
print("PASS raw/index outcome isolation, chronological guards and future history rejection")

assert set(plan["lineage"])==set(plan["specs"])
assert all(v["parentIds"]==[lab.spec_id(entry["spec"])] for k,v in plan["lineage"].items() if plan["origins"][k]=="inherited")
assert all(not v["parentIds"] for k,v in plan["lineage"].items() if plan["origins"][k]=="fresh")
print("PASS expanded model lineage")
