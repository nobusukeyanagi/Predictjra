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

# The fourth score slot reserves the best exploration result, even when
# it is no longer in the active parent pool. Research scores alone rank it.
labelled=[{**e,"category":"selection-evolve"} for e in entries]
labelled[10]={**labelled[10],"category":"selection-explore"}
labelled[12]={**labelled[12],"category":"selection-explore"}
priority=select_parents(labelled,theory.effective_identifier)
assert [e["id"] for e in priority[:4]]==[e["id"] for e in labelled[:3]]+[labelled[10]["id"]]
assert [e["parentRole"] for e in priority]==["score"]*4+["temporal"]*2+["diversity"]*2
assert select_parents(list(reversed(labelled)),theory.effective_identifier)==priority
archived={**labelled[10],"score":95}
assert better_exploration(labelled[12],archived)==archived
assert select_parents(labelled[:10],theory.effective_identifier,exploration_best=archived)[3]["id"]==archived["id"]
already=[{**e,"category":"selection-explore" if i==1 else "selection-evolve"} for i,e in enumerate(entries)]
assert [e["id"] for e in select_parents(already,theory.effective_identifier)[:4]]==[e["id"] for e in entries[:4]]
equivalent={**entries[0],"id":"exploration-duplicate","category":"selection-explore","score":50}
assert [e["id"] for e in select_parents(entries,theory.effective_identifier,exploration_best=equivalent)[:4]]==[e["id"] for e in entries[:4]]
# Every score parent is used over four consecutive rounds if the pool is stable.
visited=set()
for n in range(200,204):
    for slot in range(3):
        if ("score","temporal","diversity")[(n+slot)%3]=="score":
            visited.add(parent_for_slot(priority,n,slot,VERSION)["id"])
assert visited=={e["id"] for e in priority[:4]}
assert shared_parents("shared-parents-v3") and generalization_enabled("shared-parents-v3")
assert shared_parents(VERSION) and generalization_enabled(VERSION)
print("PASS exploration leader priority, historical retention, equivalent fallback and parent rotation")

# The R184 policy preserves separate generation-origin quotas and rotates
# exactly one exploration parent per expanded-evolution round.
from core.policy import NINE_PARENT_START,category_size,group_size
assert category_size(NINE_PARENT_START-1)==24 and group_size(NINE_PARENT_START-1)==8
assert category_size(NINE_PARENT_START)==27 and group_size(NINE_PARENT_START)==9
assert policy_for_round(NINE_PARENT_START-1)==VERSION
assert policy_for_round(NINE_PARENT_START)==NINE_PARENT_VERSION
nine_entries=[{**e,"category":"selection-explore" if k%3==2 else "selection-evolve"} for k,e in enumerate(entries)]
nine_pool=select_nine_parents(nine_entries,theory.effective_identifier)
assert len(nine_pool)==9
assert len({e["id"] for e in nine_pool})==9
for role in ("score","temporal","diversity"):
    role_pool=[e for e in nine_pool if e["parentRole"]==role]
    assert [e["parentSlot"] for e in role_pool]==[0,1,2]
    assert [e["category"] for e in role_pool]==["selection-evolve","selection-evolve","selection-explore"]
visits=[]
for n in range(NINE_PARENT_START,NINE_PARENT_START+3):
    used=[parent_for_slot(nine_pool,n,k,NINE_PARENT_VERSION) for k in range(3)]
    assert len({e["parentRole"] for e in used})==3
    assert sum(e["category"].endswith("-explore") for e in used)==1
    visits.extend(e["id"] for e in used)
assert len(set(visits))==9
print("PASS R184 balanced nine-parent selection and three-round rotation")
