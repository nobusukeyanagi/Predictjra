"""Exercise actual Pages ranked-parent validation at the rule cutover."""
from parent_rule_display import ranked_parent_source
from core.renewal_layout import RULE_ALLOCATION_START, ranked_rule_counts, ROLES

def roles(n,count):
    return {role:{"rank":i+1,"label":f"R{n}-{i+1:02d}"} for i,role in enumerate(ROLES[:count])}

def rejects(value):
    try:
        ranked_parent_source(value)
    except ValueError:
        return
    raise AssertionError("invalid ranked parent accepted")

for n in (RULE_ALLOCATION_START-2,RULE_ALLOCATION_START-1,RULE_ALLOCATION_START,RULE_ALLOCATION_START+1):
    count=ranked_rule_counts(n+1)[0]
    assert ranked_parent_source(roles(n,count))==(n,count)
    rejects(roles(n,2 if count==1 else 1))
    bad=roles(n,count);bad[ROLES[0]]["rank"]=2;rejects(bad)
    bad=roles(n,count);bad[ROLES[0]]["label"]=f"R{n}-13";rejects(bad)
    if count>1:
        bad=roles(n,count);bad[ROLES[1]]["label"]=f"R{n-1}-02";rejects(bad)
rejects({})
print("PASS ranked parent source validation across rule allocation boundary")
