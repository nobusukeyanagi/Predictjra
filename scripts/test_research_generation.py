"""Research-only generation, diversity, local probes and unchanged scoring."""
from copy import deepcopy
from core.research_generation import *
from core.research_metrics import research_score
import theory_lab as theory

def row(score):
    return {"win":score,"tri":score,"winStake":100,"triStake":100}
def record(values):
    return {"yearly":{str(y):row(v) for y,v in zip(range(2022,2027),values)},
            "development":row(sum(values[:3])/3)}
a=record([150,50,100,10,10]);b=record([90,90,90,999,999])
assert temporal_profile(b,[2022,2023,2024])["score"]>temporal_profile(a,[2022,2023,2024])["score"]
changed=deepcopy(b);changed["yearly"]["2025"]=row(0);changed["yearly"]["2026"]=row(0)
assert temporal_profile(b,[2022,2023,2024])==temporal_profile(changed,[2022,2023,2024])
assert research_score(b)==90
assert temporal_profile({"yearly":{}},[2022,2023,2024]) is None
entries=[]
for i in range(18):
    spec=theory.genome({"family":theory.FAMILIES[i%4],"main":"balanced"})
    spec["winPower"]=round(.3+i*.06,2)
    entries.append({"id":theory.identifier(spec),"spec":spec,"score":100-i,
                    "temporal":{"score":80+i}})
pool=select_parents(entries,theory.effective_identifier)
assert len(pool)==8 and len({e["id"] for e in pool})==8
assert [e["parentRole"] for e in pool]==["score"]*4+["temporal"]*2+["diversity"]*2
assert [e["id"] for e in pool[:4]]==[e["id"] for e in entries[:4]]
assert pool==select_parents(list(reversed(entries)),theory.effective_identifier)
parents=[e["spec"] for e in pool]
lineage={};specs=selection_candidates(179,0,0,parents,24,"inherited",lineage)
assert len(specs)==24 and specs==selection_candidates(179,0,0,parents,24,"inherited",{})
assert {v["generationProfile"] for v in lineage.values()} >= {"local","simple","broad","fusion"}
assert all(len(v["changesFromFirstSeed"])==1 for v in lineage.values() if v["localPerturbation"])
fresh={};assert len(selection_candidates(179,0,2,[],24,"fresh",fresh))==24
assert all(not v["parentIds"] for v in fresh.values())
p={"parentEvidence":{"a":{"score":90,"snapshot":"same"}},"lineage":{"b":{"localPerturbation":True,"parentIds":["a"]}}}
assert local_evidence(p,[{"id":"b","score":92}],"same")==[{"parentId":"a","childId":"b","scoreGap":2}]
assert not local_evidence(p,[{"id":"b","score":92}],"other")
print("PASS temporal research folds, diverse parent slots, local/simple/fusion/fresh generation and strict snapshot evidence")

# Stagnation decisions must depend on research, never check scores.
from core.research_sample import sample_pick
reports=[{"round":n,"developmentYears":[2022,2023,2024],"ranked":[{"id":"a","category":"selection-evolve","development":row(99+n*.01),"check":row(n*100)}]} for n in range(8)]
assert stagnation(reports,["selection-evolve"],[2022,2023,2024])["selection-evolve"]["stalled"]
reports[-1]["ranked"][0]["development"]=row(101)
assert not stagnation(reports,["selection-evolve"],[2022,2023,2024])["selection-evolve"]["stalled"]
lineage={};burst=selection_candidates(200,0,0,parents,24,"inherited",lineage,stalled=True)
assert len(burst)==24 and {"breakout","structural","fusion","local"}<={v["generationProfile"] for v in lineage.values()}
assert any(s.get("structure")=="portfolio" for s in burst)
assert sample_pick({"axes":[1,2],"opponents":[3,4]})==sample_pick({"axes":[1,2],"opponents":[4,3]})
rows=[dict(horse_number=j,d3_win_prob=.25-.025*j,d3_top3_prob=.8-.08*j,d3_market_prob=.22-.025*j,d3_ev=.6+.1*j,direct_ev=.6+.1*j,distance_strength=.5,surface_dirt=0) for j in range(1,7)]
for spec in burst:
    p=theory.choose(rows,set(),4,spec)
    assert len(set(p["axes"]+p["opponents"]))==4+spec["delta"]
from raw_racing_research import configuration,index_estimators,select
import numpy as np
for alg in ("histogram","logistic","extra-trees"):
    cfg={**configuration(200),"algorithm":alg}
    for model in index_estimators(cfg):
        x=np.arange(400,dtype=float).reshape(100,4);x[0,0]=np.nan
        model.fit(x,np.arange(100)%2)
        assert model.predict_proba(x[:3]).shape==(3,2)
for structure in ("additive","race-switch","portfolio"):
    p=select([{"no":j} for j in range(1,7)],np.array([.24,.22,.17,.15,.13,.09]),np.array([.7,.6,.5,.45,.4,.35]),np.ones(6)/6,{"opponents":[3,4]},{"edge":.45,"place":.35,"delta":0,"minWinRatio":.45,"structure":structure})
    assert len(set(p["axes"]+p["opponents"]))==4
print("PASS breakthrough profiles, research-only stagnation and alternative inference contracts")
