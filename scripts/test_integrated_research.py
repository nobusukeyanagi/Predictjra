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
print("PASS historical index plans retain their original allocation and checkpoints")

# The new policy reserves all three exploration model slots for fresh configurations.
from core.research_generation import VERSION as generation_version
for n in (219,220):
    shared_plan={"specs":{},"generationPolicy":generation_version}
    add_candidates(shared_plan,{"round":n},"raw-frozen",lambda *args:{},parents={"index":[entry]})
    assert len(shared_plan["specs"])==48
    assert list(shared_plan["origins"].values()).count("fresh")==24
    assert list(shared_plan["origins"].values()).count("inherited")==24
    for k,category in shared_plan["categories"].items():
        ids=shared_plan["lineage"][k]["parentIds"]
        assert ids==([lab.spec_id(entry["spec"])] if category=="index-evolve" else [])
print("PASS shared parent evolution and three wholly fresh exploration models")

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


# Raw-only models ignore their unused recalculated-index settings. The actual
# selection policy remains part of effective theory identity.
from core.index_score_cache import effective_index_identifier,effective_model_config
from copy import deepcopy
raw_spec={"family":"expanded","config":{**configuration(2),"source":"raw"},"policy":{"edge":0.,"place":.35,"delta":0,"minWinRatio":.45}}
equivalent=deepcopy(raw_spec)
equivalent["config"]["index"]["runs"]+=1
equivalent["config"]["minWinRatio"]=.8
assert effective_index_identifier(raw_spec)==effective_index_identifier(equivalent)
different=deepcopy(equivalent);different["policy"]["delta"]=1
assert effective_index_identifier(raw_spec)!=effective_index_identifier(different)
assert effective_model_config({**raw_spec["config"],"source":"hybrid"})!=effective_model_config(raw_spec["config"])
# New plans must avoid the equivalent prior candidates while keeping all slots.
old_ids={effective_index_identifier(s) for s in plan["specs"].values()}
third={"specs":{}}
add_candidates(third,{"round":109},"raw-frozen",lambda *args:{},parents=parents,effective_seen=old_ids)
assert len(third["specs"])==48
assert not old_ids & {effective_index_identifier(s) for s in third["specs"].values()}
with TemporaryDirectory() as tmp:
    root=Path(tmp)
    store=root/"store"
    lab.write(store/"rounds/165/plan.json",{"sourceCommit":"frozen","rawCommit":"raw-old","specs":{"a":raw_spec}})
    with patch.object(lab,"ROOT",root),patch.object(lab,"STORE",store),patch("core.index_score_cache.raw_snapshot_identity",side_effect=lambda root,commit: "same" if commit in ("raw-old","raw-same") else "changed"):
        identical=set();lab.seen_specs({"sourceCommit":"frozen"},index_effective=identical,raw_commit="raw-same")
        assert identical=={effective_index_identifier(raw_spec)}
        changed=set();lab.seen_specs({"sourceCommit":"frozen"},index_effective=changed,raw_commit="raw-corrected")
        assert not changed
print("PASS effective index theory deduplication, raw snapshot isolation and unchanged 48 candidate count")

# The class variants are present without changing the 24+24 index budget.
for category in ("index-evolve","index-explore"):
    configs={lab.sha(s["config"]):s["config"] for k,s in plan["specs"].items() if plan["categories"][k]==category}
    assert {c.get("raceClassMode") for c in configs.values()} == {None,"current","transition"}
assert sum(raw.race_class_vector("GI"))==1
assert raw.race_class_vector("GI")!=raw.race_class_vector("GII")
assert raw.race_class_vector("not-known")==raw.race_class_vector(None)
assert len(raw.class_features("transition","1勝",{"name":"test"},{}))==2*len(raw.RACE_CLASSES)
assert len(raw.class_features("current","1勝",{"name":"test"},{}))==len(raw.RACE_CLASSES)
print("PASS optional pre-race class features and model allocation")


# Historical parsing is shared across appearances, but elapsed days and
# identity ambiguity must still be evaluated for each target race.
raw.historical_vector.cache_clear()
past={"date":"2026-11-01","horse_id":"horse-1","finish_position":"2","time":"1:34.5",
      "distance_m":"1600","last_3f":"34.8","weight_carried":"55","popularity":"3",
      "win_odds":"5.2","passing_order":"4-3","surface":"芝","track_condition":"良"}
history={raw.raw.name(horses[0]["name"]):[past]}
first=raw.features("2026-12-01",race,horses[0],history)
second=raw.features("2026-12-06",race,horses[0],history)
expected=[2.,94.5,1600.,1600./94.5,34.8,55.,3.,5.2,4,3,1.,0.,0.,1.]
np.testing.assert_array_equal(first[7:21],expected)
np.testing.assert_array_equal(second[7:21],expected)
assert first[21]==30 and second[21]==35
assert raw.historical_vector.cache_info().hits==1
changed_history={raw.raw.name(horses[0]["name"]):[{**past,"time":"1:35.5"}]}
assert raw.features("2026-12-06",race,horses[0],changed_history)[8]==95.5
ambiguous={raw.raw.name(horses[0]["name"]):[past,{**past,"horse_id":"other"}]}
assert raw.features("2026-12-06",race,horses[0],ambiguous)[6]==0
# Verify all source branches use the same exact vectors as the old composition.
# Recalculated-index models consume the enriched prior rows, as in the real chronological reader.
history={raw.raw.name(horses[0]["name"]):ix.Context().enrich([past],past["date"])}
for source in ("raw","existing","recalculated","hybrid","index-blend","full"):
    for mode in ("all","form","speed"):
        config={**configuration(2),"source":source,"featureMode":mode,"index":cfg}
        vectors=[raw.features(target_day,race,h,history) for h in horses]
        subset=[raw.feature_subset(x,mode) for x in vectors]
        existing=[ix.existing(h) for h in horses]
        recalculated=ix.recalculate(target_day,race,horses,history,cfg,raw.raw.name)
        expected_vectors={
            "raw":subset,"existing":[x[:7]+e for x,e in zip(vectors,existing)],
            "recalculated":[x[:7]+z for x,z in zip(vectors,recalculated)],
            "hybrid":[x+z for x,z in zip(subset,recalculated)],
            "index-blend":[x[:7]+e+z for x,e,z in zip(vectors,existing,recalculated)],
            "full":[x+e+z for x,e,z in zip(subset,existing,recalculated)]
        }[source]
        _,actual=raw.score_index_race(config,target_day,race,horses,history,True,None)
        np.testing.assert_array_equal(actual,expected_vectors)
print("PASS cached historical feature parity and all six feature branches")

# The new policy uses six models, each with all nine edge/place pairs.
from core.research_generation import NINE_PARENT_VERSION
from core.policy import NINE_PARENT_START
p9={"specs":{},"generationPolicy":NINE_PARENT_VERSION,"categorySize":27,"groupSize":9}
add_candidates(p9,{"round":NINE_PARENT_START},"raw-frozen",lambda *args:{},parents={"index":[entry]})
assert len(p9["specs"])==54
for cat in ("index-evolve","index-explore"):
    specs=[v for k,v in p9["specs"].items() if p9["categories"][k]==cat]
    assert len(specs)==27
    configs={lab.sha(v["config"]) for v in specs}
    assert len(configs)==3
    for config in configs:
        assert {(v["policy"]["edge"],v["policy"]["place"]) for v in specs if lab.sha(v["config"])==config}=={(e,p) for e in (0.,.45,.7) for p in (0.,.35,.7)}
print("PASS R184 six models and nine policies each")

# Public R189: 24 selection-only theories and three theories on one new model.
from core.policy import SPLIT_INDEX_EVOLUTION_START
from core.index_score_cache import effective_model_config
from integrated_research import model_upgrade_slot
from core.research_generation import parent_for_slot
from collections import Counter
assert SPLIT_INDEX_EVOLUTION_START == 297
slots=[{"parentRole":role,"parentSlot":i,
        "spec":{"family":"expanded","config":{**configuration(200+j*3+i),"window":22000+1000*(j*3+i)},
                "policy":{"edge":.45,"place":.35,"delta":i-1,"minWinRatio":.45}},
        "score":90}
       for j,role in enumerate(("score","temporal","diversity")) for i in range(3)]
visited=set()
for round_no in range(SPLIT_INDEX_EVOLUTION_START-1,SPLIT_INDEX_EVOLUTION_START+2):
    split={"specs":{}, "generationPolicy":NINE_PARENT_VERSION, "categorySize":27, "groupSize":9}
    add_candidates(split,{"round":round_no},"raw-frozen",lambda *args:{},parents={"index":slots})
    assert len(split["specs"])==54
    assert len({effective_index_identifier(v) for v in split["specs"].values()})==54
    evolved=[(v,split["lineage"][k]) for k,v in split["specs"].items() if split["categories"][k]=="index-evolve"]
    assert len(evolved)==27
    if round_no < SPLIT_INDEX_EVOLUTION_START:
        assert all(l["generationProfile"] not in ("selection-only","index-only","joint") for _,l in evolved)
        continue
    chosen=[parent_for_slot(slots,round_no,i,NINE_PARENT_VERSION) for i in range(3)]
    by_id={lab.spec_id(e["spec"]):e["spec"] for e in chosen}
    upgraded=lab.spec_id(chosen[model_upgrade_slot(round_no)]["spec"])
    visited.add(upgraded)
    assert Counter(l["generationProfile"] for _,l in evolved)=={"selection-only":24,"index-only":1,"joint":2}
    assert Counter(l["parentIds"][0] for _,l in evolved if l["generationProfile"]=="selection-only")=={k:8 for k in by_id}
    new_models=set()
    for v,l in evolved:
        k=l["parentIds"][0]
        original=by_id[k]
        mode=l["generationProfile"]
        same_model=effective_model_config(v["config"])==effective_model_config(original["config"])
        assert same_model == (mode=="selection-only")
        assert (v["policy"]==original["policy"]) == (mode=="index-only")
        if mode=="selection-only":
            assert v["config"]==original["config"]
        else:
            assert k==upgraded
            new_models.add(lab.sha(effective_model_config(v["config"])))
    assert len(new_models)==1
    assert len({lab.sha(effective_model_config(v["config"])) for v,_ in evolved})==4
    assert len({lab.sha(effective_model_config(v["config"])) for v in split["specs"].values()})==7
    assert sum(c=="index-explore" for c in split["categories"].values())==27
    retry={"specs":{}, "generationPolicy":NINE_PARENT_VERSION, "categorySize":27, "groupSize":9}
    add_candidates(retry,{"round":round_no},"raw-frozen",lambda *args:{},parents={"index":slots})
    assert split==retry
    # All previous theories can be excluded without abandoning the quotas.
    retry={"specs":{}, "generationPolicy":NINE_PARENT_VERSION, "categorySize":27, "groupSize":9}
    add_candidates(retry,{"round":round_no},"raw-frozen",lambda *args:{},parents={"index":slots},
                   effective_seen={effective_index_identifier(v) for v in split["specs"].values()})
    assert len(retry["specs"])==54
    assert not {effective_index_identifier(v) for v in split["specs"].values()} & {effective_index_identifier(v) for v in retry["specs"].values()}
assert {lab.spec_id(parent_for_slot(slots,n,model_upgrade_slot(n),NINE_PARENT_VERSION)["spec"]) for n in range(SPLIT_INDEX_EVOLUTION_START,SPLIT_INDEX_EVOLUTION_START+9)}=={lab.spec_id(e["spec"]) for e in slots}
for entries in ([],[entry]):
    bootstrap={"specs":{}, "generationPolicy":NINE_PARENT_VERSION, "categorySize":27, "groupSize":9}
    add_candidates(bootstrap,{"round":SPLIT_INDEX_EVOLUTION_START},"raw-frozen",lambda *args:{},parents={"index":entries})
    assert len(bootstrap["specs"])==54
    assert Counter(l["generationProfile"] for k,l in bootstrap["lineage"].items() if bootstrap["categories"][k]=="index-evolve")=={"selection-only":24,"index-only":1,"joint":2}
print("PASS R189 selection-focused evolution, one upgraded model, exact inheritance, deterministic generation, deduplication, bootstrap and nine-slot rotation")

from core.policy import PAIRED_INDEX_START, category_counts
assert category_counts(PAIRED_INDEX_START)=={"selection-evolve":27,"selection-explore":27,"index-evolve":36,"index-explore":18}
assert category_counts(PAIRED_INDEX_START-1)==dict.fromkeys(category_counts(PAIRED_INDEX_START),27)
for n in range(PAIRED_INDEX_START,PAIRED_INDEX_START+3):
    p={"specs":{},"generationPolicy":NINE_PARENT_VERSION,"categorySize":27,"groupSize":9}
    add_candidates(p,{"round":n},"raw-frozen",lambda *a:{},parents={"index":slots})
    assert Counter(p["categories"].values())=={"index-evolve":36,"index-explore":18}
    assert Counter(l["generationProfile"] for l in p["lineage"].values())=={"selection-only":18,"index-only":3,"joint":15,"fresh":18}
    assert len({lab.sha(effective_model_config(s["config"])) for s in p["specs"].values()})==9
    by_id={lab.spec_id(e["spec"]):e["spec"] for e in slots}
    for k,s in p["specs"].items():
        l=p["lineage"][k]
        if l["generationProfile"]=="fresh":assert not l["parentIds"];continue
        parent=by_id[l["parentIds"][0]]
        assert (s["config"]==parent["config"])==(l["generationProfile"]=="selection-only")
        assert (s["policy"]==parent["policy"])==(l["generationProfile"]=="index-only")
    for parent_id in {l["parentIds"][0] for l in p["lineage"].values() if l["parentIds"]}:
        group=[(p["specs"][k],l["generationProfile"]) for k,l in p["lineage"].items() if l["parentIds"]==[parent_id]]
        assert Counter(mode for _,mode in group)=={"selection-only":6,"index-only":1,"joint":5}
        assert all(s["policy"] in [t["policy"] for t,m in group if m=="selection-only"] for s,m in group if m=="joint")
    retry={"specs":{},"generationPolicy":NINE_PARENT_VERSION}
    add_candidates(retry,{"round":n},"raw-frozen",lambda *a:{},parents={"index":slots},effective_seen={effective_index_identifier(s) for s in p["specs"].values()})
    assert len(retry["specs"])==54
print("PASS R191 nine-model pairing, matched policies and 36/18 research quotas")
