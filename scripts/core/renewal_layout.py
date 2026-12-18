"""Isolated R201 model-layout contract; never starts or persists a research round.

Model adapters supply actual inference settings and policy specs. This layer
enforces the shared parent rotation, distinct models and exact policy quotas.
"""
from collections import Counter
from copy import deepcopy
from hashlib import sha256
import json
import math

START=201
PARENT_RESELECTION_START=297
CULTIVATION_START=366
RULE_ALLOCATION_START=376

def ranked_rule_counts(round_no):
    """Retained, evolved, explored shared rules; preserve historical plans."""
    return (1,5,6) if round_no>=RULE_ALLOCATION_START else (2,6,4)
CULTIVATION_ROLES=("A","B","C","D","E")

def model_count(round_no):
    return 12 if round_no>=CULTIVATION_START else 9

HEATS=("A","B","C")
ROLES=("score","stability","expansion")
ROLE_LABELS=dict(zip(ROLES,("高評価","安定性","独自性")))
GROUPS=("maintain","improve","explore")
# Stable machine identifiers; Japanese public names approved 2026-12-15.
GROUP_LABELS=dict(zip(GROUPS,("継承","進化","探索")))
POLICIES_PER_MODEL=12
FIXED_COMMON_POLICIES=4
UPDATED_COMMON_POLICIES=4
COMMON_POLICIES=FIXED_COMMON_POLICIES+UPDATED_COMMON_POLICIES
SPECIFIC_POLICIES=4

def fingerprint(value):
    return sha256(json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()

def _fraction(value):
    value=float(value)
    if not math.isfinite(value) or not 0<=value<=1:raise ValueError("originality must be a fraction in [0,1]")
    return value

def pair_originality(structure_difference,prediction_difference):
    return (_fraction(structure_difference)+_fraction(prediction_difference))/2

def originality(entry,others,diversity):
    return min((_fraction(diversity(entry,p)) for p in others),default=1.)

def originality_score(entry,others,diversity):
    score=float(entry["researchScore"])
    if not math.isfinite(score) or score<0:raise ValueError("invalid research score")
    return score*(1+originality(entry,others,diversity))/2

def representatives(entries,identity):
    """Use each model's best research-scored rule, never the judgment score."""
    selected={}
    for e in sorted(entries,key=lambda x:(-x["researchScore"],x["id"])):
        selected.setdefault(identity(e),e)
    return list(selected.values())

def select_parent_models(entries,identity,stability,diversity,*,first_existing=None):
    """Initial selection; research-only metrics, distinct model identities."""
    ranked=representatives(entries,identity)
    result={role:[] for role in ROLES};selected=[];used=set()
    def take(role,entry):
        key=identity(entry)
        if key in used:raise ValueError("duplicate parent model")
        used.add(key);selected.append(entry);result[role].append(deepcopy(entry))
    if first_existing is not None:
        matches=[e for e in entries if e["id"]==first_existing]
        if len(matches)!=1:raise ValueError("initial existing model missing")
        take("score",next(e for e in ranked if identity(e)==identity(matches[0])))
    for role in ROLES:
        while len(result[role])<3:
            eligible=[e for e in ranked if identity(e) not in used]
            if not eligible:raise ValueError("nine distinct parent models required")
            if role=="score":entry=eligible[0]
            elif role=="stability":entry=max(eligible,key=lambda e:(stability(e),e["researchScore"],e["id"]))
            else:entry=max(eligible,key=lambda e:(originality_score(e,selected,diversity),e["researchScore"],e["id"]))
            take(role,entry)
    return result

def parent_slot_count(parents):
    if set(parents)!=set(ROLES):raise ValueError("invalid parent roles")
    counts={len(parents[r]) for r in ROLES}
    if counts not in ({1},{3}):raise ValueError("invalid parent slot count")
    return counts.pop()

def active_slot(round_no,parents):
    count=parent_slot_count(parents)
    if round_no<START:raise ValueError("legacy round")
    return (round_no-START)%count

def update_heat_parents(round_no,parents,entries,identity,stability,diversity):
    """Update only the active heat, without moving any occupied parent slot.

    Each slot compares its representative and all eligible researched models.
    For originality, compare all eight *other* currently occupied slots after
    the earlier role updates. Strict score improvement or better research
    score on a metric tie wins; exact ties retain the incumbent.
    """
    count=parent_slot_count(parents)
    result=deepcopy(parents)
    if len({identity(e) for role in ROLES for e in result[role]})!=3*count:raise ValueError("duplicate parents")
    slot=active_slot(round_no,parents)
    for role in ROLES:
        current=result[role][slot]
        others=[e for r in ROLES for i,e in enumerate(result[r]) if (r,i)!=(role,slot)]
        occupied={identity(e) for e in others}
        candidates=representatives([current,*entries],identity)
        incumbent=next(e for e in candidates if identity(e)==identity(current))
        def quality(e):
            research=e["researchScore"]
            metric=research if role=="score" else stability(e) if role=="stability" else originality_score(e,others,diversity)
            if not math.isfinite(metric):raise ValueError("invalid parent metric")
            return metric,research
        best=incumbent
        for e in candidates:
            if identity(e) not in occupied and quality(e)>quality(best):best=e
        result[role][slot]=deepcopy(best)
    if len({identity(e) for role in ROLES for e in result[role]})!=3*count:raise ValueError("duplicate updated parents")
    return result

def reselect_parent_models(entries,identity,stability,diversity,*,expected_models=9):
    """Select three distinct representatives from all researched models.

    No previous-role reservation and no extra reference rule: every model
    competes on its best research-scored candidate among the common twelve.
    Ties use research score and deterministic theory identity.
    """
    remaining=representatives(entries,identity)
    if len(remaining)!=expected_models:
        raise ValueError("incomplete researched model pool")
    selected=[]
    for role in ROLES:
        def quality(e):
            research=e["researchScore"]
            metric=research if role=="score" else stability(e) if role=="stability" else originality_score(e,selected,diversity)
            if not math.isfinite(metric):raise ValueError("invalid parent metric")
            return (-metric,-research,e["id"])
        best=min(remaining,key=quality)
        selected.append(best)
        remaining=[e for e in remaining if identity(e)!=identity(best)]
    return {role:[deepcopy(e)] for role,e in zip(ROLES,selected)}

def heat_for_round(round_no,single=False):
    if round_no<START:
        raise ValueError("legacy round has no heat")
    return 'A' if single else HEATS[(round_no-START)%len(HEATS)]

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
    models=[];model_ids=set();theory_ids=set();shared_version=None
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
            if len(shared)!=COMMON_POLICIES or len(local)!=SPECIFIC_POLICIES:
                raise ValueError("expected four fixed common, four updated common and four model-specific rules")
            version=fingerprint(shared)
            if shared_version is None:shared_version=version
            elif version!=shared_version:raise ValueError("all models must use the same ordered common rules")
            if len({fingerprint(p) for p in shared+local})!=POLICIES_PER_MODEL:
                raise ValueError("duplicate rule within model")
            theories=[]
            for kind,policies in (("fixed-common",shared[:FIXED_COMMON_POLICIES]),
                                  ("updated-common",shared[FIXED_COMMON_POLICIES:]),("specific",local)):
                for policy in policies:
                    tid=policy_identity(model,policy)
                    if tid in theory_ids:raise ValueError("duplicate effective theory")
                    theory_ids.add(tid);theories.append({"id":tid,"kind":kind,"policy":deepcopy(policy)})
            models.append({"group":group,"role":role,"parentSlot":slot if parent is not None else None,
                           "parentId":parent["id"] if parent is not None else None,
                           "model":model,"modelIdentity":key,"theories":theories})
    if Counter(m["group"] for m in models)!=dict.fromkeys(GROUPS,3) or len(theory_ids)!=108:
        raise ValueError("invalid layout cardinality")
    return {"round":round_no,"heat":heat_for_round(round_no),"models":models,"categoryCounts":dict.fromkeys(GROUPS,36),"theoryCount":108,"commonRuleVersion":shared_version}


# Q1-Q21 research-only metrics. The real model adapter must provide complete
# research race identities and eight same-version common-rule predictions.
RESEARCH_YEARS=(2020,2021,2022,2023,2024)
STRUCTURE_WEIGHTS={"data":.30,"method":.30,"coefficients":.20,"trainingRange":.10,"trainingSettings":.10}

def period_research_score(yearly,years):
    from .research_metrics import mean_roi,totals
    rows=[yearly[str(y)] for y in years]
    fields=("win","tri","winStake","triStake")
    for row in rows:
        if any(not isinstance(row[k],(int,float)) or not math.isfinite(row[k]) or row[k]<0 for k in fields):
            raise ValueError("invalid annual totals")
        if not row["winStake"] or not row["triStake"]:raise ValueError("missing annual stake")
    score=mean_roi(totals({k:sum(row[k] for row in rows) for k in fields}))
    if score is None:raise ValueError("undefined research score")
    return score

def five_year_stability(yearly):
    values=[min(period_research_score(yearly,RESEARCH_YEARS[:i]),
                period_research_score(yearly,RESEARCH_YEARS[i:i+1]))
            for i in range(1,len(RESEARCH_YEARS))]
    return sum(values)/len(values)

def weighted_structure_difference(differences):
    if set(differences)!=set(STRUCTURE_WEIGHTS):raise ValueError("all five structure classes required")
    return _fraction(sum(STRUCTURE_WEIGHTS[k]*_fraction(differences[k]) for k in STRUCTURE_WEIGHTS))

def race_prediction_difference(left,right):
    def picks(row):
        axes=tuple(row["axes"]); opponents=set(row["opponents"])
        if len(axes)!=2 or len(set(axes))!=2:raise ValueError("expected distinct main and second")
        if len(opponents)!=len(row["opponents"]):raise ValueError("duplicate opponent")
        return axes,opponents
    a,x=picks(left);b,y=picks(right)
    # Jaccard set difference: order irrelevant, both empty means identical.
    union=x|y
    return .5*(a[0]!=b[0])+.25*(a[1]!=b[1])+.25*(len(x^y)/len(union) if union else 0.)

def full_rule_prediction_difference(left,right,race_ids):
    """One rule; reject missing, extra or duplicate race coverage."""
    ids=tuple(race_ids);expected=set(ids)
    if not ids or len(ids)!=len(expected) or set(left)!=expected or set(right)!=expected:
        raise ValueError("full identical research race coverage required")
    return math.fsum(race_prediction_difference(left[r],right[r]) for r in ids)/len(ids)

def full_common_prediction_difference(left,right,rule_ids,race_ids):
    """Eight common rules, every research race, equal weight per rule.
    Per-rule results can be reused by the integration layer after verifying
    full model, rule, data, code, period and evaluation dependency keys.
    """
    rules=tuple(rule_ids);races=tuple(race_ids)
    if len(rules)!=COMMON_POLICIES or len(set(rules))!=COMMON_POLICIES or set(left)!=set(rules) or set(right)!=set(rules):
        raise ValueError("eight identical common rules required")
    return math.fsum(full_rule_prediction_difference(left[k],right[k],races) for k in rules)/len(rules)
