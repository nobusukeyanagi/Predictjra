"""Isolated boundary tests with fictional evaluation records."""
import copy,json
from pathlib import Path
from core.renewal_boundary import *
from core.renewal_generation import generate
from core.renewal_rules import INITIAL_UPDATED_RULES
root=Path(__file__).resolve().parents[1]
parents=json.loads((root/"data/history_cache/continuous_lab/renewal_initial_parents.json").read_text())["parents"]
layout=generate(204,parents)
years=(*RESEARCH_YEARS,2025,2026);counts={str(y):10 for y in years};snapshot="fixture"
def row(tid,dev,check=90,ys=years):
    return {"id":tid,"snapshot":snapshot,"yearly":{str(y):{"n":10,"win":10*(dev if y<2025 else check),
          "tri":10*(dev if y<2025 else check),"winStake":1000,"triStake":1000} for y in ys}}
records={t["id"]:row(t["id"],80+i/10) for i,m in enumerate(layout["models"]) for t in m["theories"]}
winner=sorted(records)[0]
records[winner]=row(winner,120,80)
parent_records={model_id(p):row(p["id"],p["researchScore"]) for ps in parents.values() for p in ps}
inc=row("incumbent",100,90)
kw=dict(years=years,counts=counts,snapshot=snapshot,diversity=lambda a,b:.5)
before=copy.deepcopy(parents)
result=finalize(layout,records,parents,parent_records,inc,**kw)
assert result["selected"]["id"]==winner and result["adoption"]["checks"]=={"researchImprovement":True,"checkImprovement":False}
assert not result["adoption"]["qualified"] and not result["adoption"]["productionPromoted"]
assert parents==before
assert all(result["parents"][role][i]["modelId"]==parents[role][i]["modelId"] for role in ROLES for i in (1,2))
changed=copy.deepcopy(records);changed[winner]=row(winner,120,110)
assert finalize(layout,changed,parents,parent_records,inc,**kw)["adoption"]["qualified"]
assert finalize(layout,changed,parents,parent_records,inc,**kw)["selected"]["id"]==winner
# Judge-period values never choose the model, rule or representative.
assert [result["parents"][r][i]["modelId"] for r in ROLES for i in range(3)]==[finalize(layout,changed,parents,parent_records,inc,**kw)["parents"][r][i]["modelId"] for r in ROLES for i in range(3)]
bad=copy.deepcopy(records);bad.pop(winner)
try:finalize(layout,bad,parents,parent_records,inc,**kw)
except ValueError:pass
else:raise AssertionError("missing theory accepted")
mids=[m["modelIdentity"] for m in layout["models"]]
bank={}
for i,r in enumerate(INITIAL_UPDATED_RULES):
    bank[fingerprint(r)]={"rule":r,"scores":{m:row(m,70+i,ys=RESEARCH_YEARS) for m in mids}}
r={"winWeight":.63,"winCap":None,"triCap":None};k=fingerprint(r)
bank[k]={"rule":r,"individual":True,"scores":{m:row(m,72,ys=RESEARCH_YEARS) for m in mids}}
review=review_common(INITIAL_UPDATED_RULES,mids,bank,{str(y):10 for y in RESEARCH_YEARS},snapshot)
assert review["replacement"]["slot"]==0 and review["updated"][0]==r
assert review["updated"][1:]==list(INITIAL_UPDATED_RULES[1:])
bank[k]["scores"].pop(mids[0])
assert review_common(INITIAL_UPDATED_RULES,mids,bank,{str(y):10 for y in RESEARCH_YEARS},snapshot)["replacement"] is None
# Former fixed slot zero can now be replaced, with the same strict gate.
from core.renewal_rules import INITIAL_COMMON_RULES
full={}
for i,rule in enumerate(INITIAL_COMMON_RULES):
    full[fingerprint(rule)]={"rule":rule,"scores":{m:row(m,65+i,ys=RESEARCH_YEARS) for m in mids}}
full[k]={"rule":r,"individual":True,"scores":{m:row(m,67,ys=RESEARCH_YEARS) for m in mids}}
new=review_common(INITIAL_COMMON_RULES,mids,full,{str(y):10 for y in RESEARCH_YEARS},snapshot)
assert new["replacement"]["slot"]==0 and new["updated"][0]==r and len(new["updated"])==8
from core.renewal_review import review_candidate
assert review_candidate(list(INITIAL_COMMON_RULES),full,mids,8)==k
print("PASS isolated full-boundary decisions, strict adoption, heat-local parents, shared-rule review")
