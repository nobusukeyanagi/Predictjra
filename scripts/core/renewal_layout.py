"""Isolated R201 model-layout contract; never starts or persists a research round.

Model adapters supply actual inference settings and policy specs. This layer
enforces the shared parent rotation, distinct models and exact policy quotas.
"""
from collections import Counter
from copy import deepcopy
from hashlib import sha256
import json

START=201
HEATS=("A","B","C")
ROLES=("score","stability","expansion")
GROUPS=("maintain","improve","explore")
# Stable machine identifiers; Japanese public names approved 2026-12-15.
GROUP_LABELS=dict(zip(GROUPS,("継承","進化","探索")))
POLICIES_PER_MODEL=12
COMMON_POLICIES=6

def fingerprint(value):
    return sha256(json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()

def select_parent_models(entries,identity,stability,diversity,*,first_existing=None):
    """Pick three distinct models per role, using research evidence only.

    Scoring adapters must expose research-period-only metrics. Stable IDs
    resolve ties. Diversity is measured against the models selected so far.
    """
    ranked=sorted(entries,key=lambda e:(-e["researchScore"],e["id"]))
    result={role:[] for role in ROLES};selected=[];used=set()
    def take(role,entry):
        key=identity(entry)
        if key in used:raise ValueError("duplicate parent model")
        used.add(key);selected.append(entry);result[role].append(deepcopy(entry))
    if first_existing is not None:
        matches=[e for e in ranked if e["id"]==first_existing]
        if len(matches)!=1:raise ValueError("initial existing model missing")
        take("score",matches[0])
    for role in ROLES:
        while len(result[role])<3:
            eligible=[e for e in ranked if identity(e) not in used]
            if not eligible:raise ValueError("nine distinct parent models required")
            if role=="score":entry=eligible[0]
            elif role=="stability":entry=max(eligible,key=lambda e:(stability(e),e["researchScore"],e["id"]))
            else:entry=max(eligible,key=lambda e:(min((diversity(e,p) for p in selected),default=1),e["researchScore"],e["id"]))
            take(role,entry)
    return result

def heat_for_round(round_no):
    if round_no<START:
        raise ValueError("legacy round has no heat")
    return HEATS[(round_no-START)%len(HEATS)]

def heat_round_rows(completed_rounds, active_round=None):
    """Show verified actual usage, never infer completed rounds or planned work."""
    last={h:None for h in HEATS}
    for n in completed_rounds:
        if n<START:
            continue
        h=heat_for_round(n)
        last[h]=max(last[h] or n,n)
    active_heat=heat_for_round(active_round) if active_round is not None else None
    if active_round is not None and any(n is not None and n>=active_round for n in last.values()):
        raise ValueError("active round must follow completed rounds")
    return [{"heat":h,"round":active_round if h==active_heat else last[h],
             "active":h==active_heat} for h in HEATS]

def build_layout(round_no,parents,*,maintain,improve,explore,identity,common,specific,policy_identity):
    """Return a validated in-memory 9-model/108-theory layout, never a plan file."""
    if round_no<START:raise ValueError("R201 contract cannot apply to legacy rounds")
    if set(parents)!=set(ROLES) or any(len(parents[r])!=3 for r in ROLES):
        raise ValueError("three parents per role required")
    parent_keys=[identity(e) for role in ROLES for e in parents[role]]
    if len(set(parent_keys))!=9:raise ValueError("duplicate parents")
    slot=(round_no-START)%3
    models=[];model_ids=set();theory_ids=set()
    for group in GROUPS:
        for role in ROLES:
            parent=parents[role][slot] if group!="explore" else None
            seed=round_no*100003+GROUPS.index(group)*1009+ROLES.index(role)*31
            model=deepcopy(maintain(parent) if group=="maintain" else improve(parent,seed) if group=="improve" else explore(role,seed))
            key=identity(model)
            if group=="maintain" and key!=identity(parent):raise ValueError("maintenance model must be unchanged")
            if group=="improve" and key==identity(parent):raise ValueError("improvement must change the model")
            if group!="maintain" and key in parent_keys:raise ValueError("new model duplicates retained parent")
            if key in model_ids:raise ValueError("duplicate model")
            model_ids.add(key)
            shared=list(common(model));local=list(specific(model,role,group,seed))
            if len(shared)!=COMMON_POLICIES or len(local)!=POLICIES_PER_MODEL-COMMON_POLICIES:
                raise ValueError("expected six common and six model-specific policies")
            theories=[]
            for kind,policies in (("common",shared),("specific",local)):
                for policy in policies:
                    tid=policy_identity(model,policy)
                    if tid in theory_ids:raise ValueError("duplicate effective theory")
                    theory_ids.add(tid);theories.append({"id":tid,"kind":kind,"policy":deepcopy(policy)})
            models.append({"group":group,"role":role,"parentSlot":slot if parent is not None else None,
                           "parentId":parent["id"] if parent is not None else None,
                           "model":model,"modelIdentity":key,"theories":theories})
    if Counter(m["group"] for m in models)!=dict.fromkeys(GROUPS,3) or len(theory_ids)!=108:
        raise ValueError("invalid layout cardinality")
    return {"round":round_no,"heat":heat_for_round(round_no),"models":models,"categoryCounts":dict.fromkeys(GROUPS,36),"theoryCount":108}
