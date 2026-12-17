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
