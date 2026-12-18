"""Cultivation replacement flags follow the verified direct parent lineage."""
from parent_rule_display import cultivation_changes

previous=[{"id":"p1","modelId":"old1"},{"id":"p2","modelId":"old2"}]
plan={"layout":{"models":[
    {"modelIdentity":"new1","group":"cultivate","parentId":"p1"},
    {"modelIdentity":"new2","group":"cultivate","parentId":"p2"},
    {"modelIdentity":"explorer","group":"explore","parentId":None},
]}}
one={"modelId":"new1","group":"cultivate"}
two={"modelId":"new2","group":"cultivate"}
explorer={"modelId":"explorer","group":"explore"}
assert cultivation_changes(plan,[one,two],previous)==[False,False]
assert cultivation_changes(plan,[one,explorer],previous)==[False,True]
assert cultivation_changes(plan,[explorer,two],previous)==[True,False]
assert cultivation_changes(plan,[explorer,one],previous)==[True,False]
assert cultivation_changes(plan,[two],previous)==[False]
assert cultivation_changes(plan,[two,one],previous[:1])==[True,False]
assert cultivation_changes(plan,[two,one],previous)==[False,False]
assert cultivation_changes(plan,[two,explorer],previous)==[False,True]
assert cultivation_changes(plan,[one,two],previous[:1])==[False,True]
assert cultivation_changes(plan,[one,two],[])==[True,True]
assert cultivation_changes(plan,[],previous)==[]
print("PASS cultivation lineage continuation, replacement and rank-independent continuity")

# All twelve previous model representatives, including losing explorers and
# replaced incumbents. A role/rank change within the same group is not promotion.
from parent_rule_display import previous_models
groups=["maintain"]*3+["improve"]*3+["cultivate"]*5+["explore"]
roles=["score","stability","expansion"]*2+list("ABCDE")+["1"]
models=[]
ranked=[]
for i,(group,role) in enumerate(zip(groups,roles)):
    mid=f"model{i}"
    theories=[{"id":f"{mid}-low","number":i*12+1},{"id":f"{mid}-best","number":i*12+2}]
    models.append({"modelIdentity":mid,"group":group,"role":role,"theories":theories})
    ranked.extend({**theory,"modelId":mid,"group":group,"role":role,
                   "researchScore":70+j,"validationScore":90-j}
                  for j,theory in enumerate(theories))
best={e["modelId"]:e for e in ranked if e["researchScore"]==71}
plan={"round":366,"layout":{"models":models}}
boundary={"round":366,"ranked":ranked[::-1],"parents":{"score":[best["model2"]],
    "stability":[best["model3"]],"expansion":[best["model6"]]}}
sources={"A":best["model11"],"B":best["model7"],"C":best["model8"],"D":best["model9"],"E":best["model10"]}
rows=previous_models(plan,boundary,sources)
assert len(rows)==12 and [r["theoryNumber"] for r in rows]==[f"R366-{i*12+2:02d}" for i in range(12)]
assert all(r["researchScore"]==71 and r["checkScore"]==89 for r in rows)
assert [r["status"] for r in rows]==[
    "retired","retired","continued","promoted","retired","retired",
    "promoted","continued","continued","continued","continued","promoted"]
assert rows[11]["nextGroup"]=="cultivate" and rows[6]["nextGroup"]=="maintain"
# Explorer directly promoted to inheritance, vacancy not yet filled.
boundary["parents"]["expansion"]=[best["model11"]]
sources.pop("A")
rows=previous_models(plan,boundary,sources)
assert rows[11]["status"]=="promoted" and rows[11]["nextGroup"]=="maintain"
assert rows[6]["status"]=="retired"
print("PASS all 12 previous model representatives and exact promotion/retirement flags")
