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
