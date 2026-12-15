"""Regression: saturated legacy blend grid still yields novel evolution."""
from core.renewal_generation import generate,model_id,FAMILIES,BLEND_WEIGHTS
from core.renewal_layout import ROLES
from copy import deepcopy
parents={}
for j,role in enumerate(ROLES):
    parents[role]=[]
    for i in range(3):
        family=FAMILIES[j]
        p={"id":f"parent-{j}-{i}","structure":{"family":family,"blend":{"family":FAMILIES[3],"weight":BLEND_WEIGHTS[i]}},"spec":{"family":family},"bestRule":{"winWeight":.45,"winCap":None,"triCap":None}}
        parents[role].append(p)
seen={model_id({"structure":{"family":f,"blend":{"family":g,"weight":w}}}) for f in FAMILIES for g in FAMILIES if f!=g for w in BLEND_WEIGHTS}
a=generate(232,parents,seen_models=seen)
assert a==generate(232,parents,seen_models=seen)
assert a["theoryCount"]==108
for m in a["models"]:
    if m["group"]=="improve":
        assert m["modelIdentity"] not in seen
        assert 1<=len(m["model"]["modelChanges"])<=3
print("PASS saturated evolution grid")
