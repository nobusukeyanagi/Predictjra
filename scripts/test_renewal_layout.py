"""Independent contract tests: no canonical plan or production writes."""
from core.renewal_layout import *
import copy

entries=[{"id":str(i),"model":str(i),"researchScore":100-i,"stable":i,"validationScore":i*99} for i in range(15)]
identity=lambda e:e["model"]
args=dict(identity=identity,stability=lambda e:e["stable"],diversity=lambda e,p:abs(int(e["model"])-int(p["model"]))/14,first_existing="0")
parents=select_parent_models(entries,**args)
assert len({identity(e) for rows in parents.values() for e in rows})==9
assert parents["score"][0]["id"]=="0"
changed=copy.deepcopy(entries)
for e in changed:e["validationScore"]=-e["validationScore"]
assert [[e["id"] for e in rows] for rows in select_parent_models(changed,**args).values()]==[[e["id"] for e in rows] for rows in parents.values()]
kwargs=dict(maintain=lambda p:p,improve=lambda p,s:{"model":"improved-"+str(s)},explore=lambda r,s:{"model":"new-"+str(s)},identity=identity,common=lambda m:range(8),specific=lambda m,r,g,s:range(8,12),policy_identity=lambda m,p:fingerprint([m["model"],p]))
original=copy.deepcopy(parents)
for n in range(201,207):
    layout=build_layout(n,parents,**kwargs)
    assert layout==build_layout(n,parents,**kwargs)
    assert layout["theoryCount"]==108 and len(layout["models"])==9
    assert layout["categoryCounts"]==dict.fromkeys(GROUPS,36)
    for role in ROLES:
        a,b,c=[m for m in layout["models"] if m["role"]==role]
        assert a["parentId"]==b["parentId"]==parents[role][(n-201)%3]["id"]
        assert c["parentId"] is None
        assert all(len(m["theories"])==12 for m in (a,b,c))
        for m in (a,b,c):
            assert [t["kind"] for t in m["theories"]]==["fixed-common"]*4+["updated-common"]*4+["specific"]*4
    assert layout["commonRuleVersion"]==fingerprint(list(range(8)))
assert parents==original
for n,updates in [(200,{}),(201,{"improve":lambda p,s:p}),(201,{"specific":lambda *a:range(6)}),(201,{"common":lambda m:list(range(7))+[m["model"]]}),(201,{"specific":lambda *a:range(4)})]:
    try:build_layout(n,parents,**{**kwargs,**updates})
    except ValueError:pass
    else:raise AssertionError("invalid renewal layout accepted")
print("PASS R201 isolated layout: nine parents, rotation, 9 models, 108 theories, no validation ranking")

assert tuple(GROUP_LABELS.values())==("継承","進化","探索")
assert tuple(GROUP_LABELS)==GROUPS

assert [heat_for_round(n) for n in range(201,207)]==list("ABCABC")
assert heat_round_rows([199,200])==[{"heat":h,"round":None,"active":False} for h in HEATS]
assert heat_round_rows([200],201)==[{"heat":"A","round":201,"active":True},{"heat":"B","round":None,"active":False},{"heat":"C","round":None,"active":False}]
assert heat_round_rows([201,202,203],204)==[{"heat":"A","round":204,"active":True},{"heat":"B","round":202,"active":False},{"heat":"C","round":203,"active":False}]
assert heat_round_rows([201,204])==[{"heat":"A","round":204,"active":False},{"heat":"B","round":None,"active":False},{"heat":"C","round":None,"active":False}]
assert build_layout(205,parents,**kwargs)["heat"]=="B"
print("PASS heat labels and verified round history")

# Originality uses the closest other parent, not the average, and preserves research quality.
assert pair_originality(.6,.4)==.5
assert originality({"id":"x"},[{"id":"a"},{"id":"b"}],lambda a,b:.2 if b["id"]=="a" else .9)==.2
assert originality_score({"researchScore":100},[{}],lambda a,b:.6)==80
try:pair_originality(1.1,0)
except ValueError:pass
else:raise AssertionError("invalid normalized difference accepted")
active=parents["score"][0]
new={"id":"new","model":"new","researchScore":200,"stable":0,"validationScore":-999}
other=copy.deepcopy(parents)
updated=update_heat_parents(201,parents,[new],identity,lambda e:e["stable"],lambda a,b:.5)
assert updated["score"][0]["id"]=="new"
assert all(updated[r][1:]==other[r][1:] for r in ROLES)
assert parents==other
assert len({identity(e) for rows in updated.values() for e in rows})==9
assert update_heat_parents(201,parents,[],identity,lambda e:e["stable"],lambda a,b:.5)==parents
assert tuple(ROLE_LABELS.values())==("高評価","安定性","独自性")
print("PASS heat-local parent updates and normalized originality adjustment")


# Exact stake-weighted period stability; judgment years never enter the score.
annual={str(y):{"win":100,"tri":100,"winStake":100,"triStake":100} for y in RESEARCH_YEARS}
annual["2020"]={"win":50,"tri":50,"winStake":100,"triStake":100}
annual["2021"]={"win":300,"tri":300,"winStake":300,"triStake":300}
assert abs(five_year_stability(annual)-(50+87.5+90+100*550/600)/4)<1e-10
annual["2025"]={"win":0,"tri":0,"winStake":1,"triStake":1}
assert abs(five_year_stability(annual)-(50+87.5+90+100*550/600)/4)<1e-10
assert abs(weighted_structure_difference(dict.fromkeys(STRUCTURE_WEIGHTS,1))-1)<1e-10
assert weighted_structure_difference({k:int(k=="data") for k in STRUCTURE_WEIGHTS})==.3
p={"axes":[1,2],"opponents":[3,4]}
q={"axes":[2,1],"opponents":[4,5]}
assert race_prediction_difference(p,p)==0
assert race_prediction_difference(p,{"axes":[1,2],"opponents":[4,3]})==0
assert abs(race_prediction_difference(p,q)-(0.75+0.25*2/3))<1e-10
rules=tuple(range(8));races=("2020-r1","2024-r2")
left={k:dict.fromkeys(races,p) for k in rules}
right=copy.deepcopy(left);right[7][races[1]]=q
assert abs(full_common_prediction_difference(left,right,rules,races)-race_prediction_difference(p,q)/16)<1e-10
for invalid_rules,invalid_races in [(rules[:-1],races),(rules,races[:1]),(rules,races+races[:1])]:
    try:full_common_prediction_difference(left,right,invalid_rules,invalid_races)
    except ValueError:pass
    else:raise AssertionError("incomplete common prediction evidence accepted")
print("PASS exact research-only stability and full common-rule prediction difference")

# New single-lineage selection: a former stability/originality model may
# become the highest-score parent. Only the current 9 x 12 candidates count.
pool=[{"id":f"{i}-{j}","model":str(i),"researchScore":score-j,
       "stable":stable,"validationScore":10000-i}
      for i,(score,stable) in enumerate([(90,95),(110,70),(100,80),(85,10),
          (84,20),(83,30),(82,40),(81,50),(80,60)]) for j in range(12)]
args=dict(identity=identity,stability=lambda e:e["stable"],
          diversity=lambda a,b:1.0 if a["model"]=="2" else 0.0)
selected=reselect_parent_models(pool,**args)
assert [selected[r][0]["model"] for r in ROLES]==["1","0","2"]
assert all(selected[r][0]["id"].endswith("-0") for r in ROLES)
assert selected==reselect_parent_models(list(reversed(pool)),**args)
assert [selected[r][0]["id"] for r in ROLES]==[reselect_parent_models([{**e,"validationScore":-e["validationScore"]} for e in pool],**args)[r][0]["id"] for r in ROLES]
# The best candidate must win regardless of its old role or origin.
explorer=[{**e,"researchScore":200-int(e["id"].split("-")[1])} if e["model"]=="8" else e for e in pool]
assert reselect_parent_models(explorer,**args)["score"][0]["model"]=="8"
try:reselect_parent_models([e for e in pool if e["model"]!="8"],**args)
except ValueError:pass
else:raise AssertionError("incomplete nine-model pool accepted")
print("PASS unrestricted nine-model reselection, distinct roles, current candidates, research-only ranking")
