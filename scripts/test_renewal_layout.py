"""Independent contract tests: no canonical plan or production writes."""
from core.renewal_layout import *
import copy

entries=[{"id":str(i),"model":str(i),"researchScore":100-i,"stable":i,"validationScore":i*99} for i in range(15)]
identity=lambda e:e["model"]
args=dict(identity=identity,stability=lambda e:e["stable"],diversity=lambda e,p:abs(int(e["model"])-int(p["model"])),first_existing="0")
parents=select_parent_models(entries,**args)
assert len({identity(e) for rows in parents.values() for e in rows})==9
assert parents["score"][0]["id"]=="0"
changed=copy.deepcopy(entries)
for e in changed:e["validationScore"]=-e["validationScore"]
assert [[e["id"] for e in rows] for rows in select_parent_models(changed,**args).values()]==[[e["id"] for e in rows] for rows in parents.values()]
kwargs=dict(maintain=lambda p:p,improve=lambda p,s:{"model":"improved-"+str(s)},explore=lambda r,s:{"model":"new-"+str(s)},identity=identity,common=lambda m:range(6),specific=lambda m,r,g,s:range(6,12),policy_identity=lambda m,p:fingerprint([m["model"],p]))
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
assert parents==original
for n,updates in [(200,{}),(201,{"improve":lambda p,s:p}),(201,{"specific":lambda *a:range(6)})]:
    try:build_layout(n,parents,**{**kwargs,**updates})
    except ValueError:pass
    else:raise AssertionError("invalid renewal layout accepted")
print("PASS R201 isolated layout: nine parents, rotation, 9 models, 108 theories, no validation ranking")

assert tuple(GROUP_LABELS.values())==("継承","進化","探索")
assert tuple(GROUP_LABELS)==GROUPS
