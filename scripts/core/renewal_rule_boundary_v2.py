"""V2 research boundary: research candidates, comparison models, incumbent.
Pure proposal; no canonical state or production writes.
"""
from copy import deepcopy
from functools import lru_cache
import math
from .renewal_generation import model_id,theory_id,initial_rule
from .renewal_layout import ROLES,RESEARCH_YEARS,heat_for_round,fingerprint,update_heat_parents,parent_slot_count,active_slot,reselect_parent_models,PARENT_RESELECTION_START
from .renewal_rule_policy import model_originality
from .renewal_rule_round_v2 import summarize,build_layout,theories
from .renewal_boundary import validate_record,evaluate_record
from select_renewal_parents import encode,rule_difference,structural

VERSION="renewal-boundary-v2"

def make_tasks(layout,parents):
    count=parent_slot_count(parents)
    if layout["heat"]!=heat_for_round(layout["round"],count==1):raise ValueError("parent/layout lineage mismatch")
    tasks={}
    rules=[r["rule"] for r in layout["ruleBank"]]
    for m in layout["models"]:
        mid=model_id(m["model"])
        tasks[mid]={"model":deepcopy(m["model"]),"theories":deepcopy(m["theories"]),"candidate":True}
    refs={}
    for role in ROLES:
        for p in parents[role]:
            mid=model_id(p)
            if mid in refs:raise ValueError("duplicate parent model")
            rule=initial_rule(p)
            tid=theory_id(p,rule)
            if mid not in tasks:
                tasks[mid]={"model":deepcopy(p),"theories":theories(p,rules),"candidate":False}
            task=tasks[mid]
            if tid not in {t["id"] for t in task["theories"]}:
                task["theories"].append({"id":tid,"policy":deepcopy(rule)})
            refs[mid]={"id":p["id"],"theory":tid}
    slot=active_slot(layout["round"],parents)
    if {model_id(parents[r][slot]) for r in ROLES}!={m["modelIdentity"] for m in layout["models"][:3]}:
        raise ValueError("retained parent slots mismatch")
    candidate_count=len(layout["models"])
    if len(tasks)!=candidate_count+3*(count-1) or sum(t["candidate"] for t in tasks.values())!=candidate_count:
        raise ValueError("invalid candidate/control model count")
    return tasks,refs

def validate_inputs(plan,workers,control):
    tasks=plan["tasks"]
    if set(workers)!=set(tasks):raise ValueError("missing candidate/control worker")
    reference=None;snapshot=None
    years=plan["years"]
    if tuple(y for y in years if y<2025)!=RESEARCH_YEARS or years!=sorted(set(years)) or not any(y>=2025 for y in years):
        raise ValueError("invalid research and judgment years")
    for mid,w in workers.items():
        if w["modelId"]!=mid or w["sourceCommit"]!=plan["source"] or w["rawCommit"]!=plan["raw"] or w["runtime"]!=plan["runtime"]:
            raise ValueError("worker input mismatch")
        coverage=w["coverage"]
        if set(coverage)!={str(y) for y in years} or any(not ids or len(ids)!=len(set(ids)) for ids in coverage.values()):
            raise ValueError("invalid ordered race coverage")
        if reference is None:reference=coverage;snapshot=w["snapshot"]
        if coverage!=reference or snapshot!=w["snapshot"]:raise ValueError("different evaluation snapshot")
        expected={t["id"] for t in tasks[mid]["theories"]}
        if set(w["records"])!=expected:raise ValueError("incomplete theory evidence")
        counts={y:len(ids) for y,ids in coverage.items()}
        for tid,row in w["records"].items():
            if row["id"]!=tid or row["coverage"]!=reference or set(row["predictions"])!=set(reference):
                raise ValueError("record provenance mismatch")
            validate_record(row,years,counts,snapshot)
            if any(len(row["predictions"][y])!=len(ids) for y,ids in reference.items()):
                raise ValueError("incomplete predictions")
    event=plan["incumbentEvent"]
    if (control["sourceCommit"]!=plan["source"] or control["rawCommit"]!=plan["raw"] or control["coverage"]!=reference
        or control["record"]["id"]!=event["id"] or control["provenance"]["eventDigest"]!=fingerprint(event)
        or control["provenance"]["kind"]!="frozen-adopted-replay"):
        raise ValueError("wrong frozen incumbent")
    counts={y:len(ids) for y,ids in reference.items()}
    fps=control["provenance"]["fingerprints"]
    if set(fps)!=set(counts) or any(fps[y]["races"]!=counts[y] for y in counts):
        raise ValueError("incomplete incumbent evidence")
    record={**control["record"],"snapshot":snapshot}
    validate_record(record,years,counts,snapshot)
    return reference,snapshot,record

def finalize(plan,workers,control):
    layout=plan["layout"]
    count=parent_slot_count(plan["parents"])
    rebuilt=build_layout(layout["round"],[{k:v for k,v in m.items() if k!="theories"} for m in layout["models"]],layout["ruleBank"],single=count==1)
    if rebuilt!=layout:raise ValueError("layout changed")
    tasks,refs=make_tasks(layout,plan["parents"])
    if tasks!=plan["tasks"] or refs!=plan["parentRefs"]:raise ValueError("task layout changed")
    coverage,snapshot,incumbent=validate_inputs(plan,workers,control)
    years=plan["years"];rules=[r["rule"] for r in layout["ruleBank"]]
    # Reuse exactly the common records for rule selection; controls and
    # native reference rules are excluded from the candidate pool.
    candidates={}
    entries=[]
    for m in layout["models"]:
        mid=m["modelIdentity"];w=workers[mid]
        selected={}
        for t in m["theories"]:
            row=w["records"][t["id"]];selected[t["id"]]=row
            e=evaluate_record({k:v for k,v in row.items() if k not in ("predictions","coverage")},years)
            entries.append({**e,"id":t["id"],"modelId":mid,"structure":deepcopy(m["model"]["structure"]),
                            "spec":deepcopy(m["model"]["spec"]),"bestRule":deepcopy(t["policy"]),
                            "group":m["group"],"role":m["role"],"number":t["number"],"ruleId":t["ruleId"]})
        candidates[mid]={**w,"records":selected}
    result=summarize(layout,candidates,source=plan["source"],raw=plan["raw"],years=years,incumbent=plan["seedParents"]["parentIds"])
    entries.sort(key=lambda e:(-e["researchScore"],e["id"]))
    winner=entries[0]
    if winner["id"]!=result["ranked"][0]["id"]:raise ValueError("candidate ranking mismatch")
    fresh={}
    for role in ROLES:
        fresh[role]=[]
        for p in plan["parents"][role]:
            mid=model_id(p);ref=refs[mid]
            row=workers[mid]["records"][ref["theory"]]
            e=evaluate_record({k:v for k,v in row.items() if k not in ("predictions","coverage")},years)
            fresh[role].append({**deepcopy(p),**e,"id":p["id"],"modelId":mid})
    @lru_cache(None)
    def vectors(mid,index):
        tid=theory_id(tasks[mid]["model"],rules[index])
        rows=workers[mid]["records"][tid]["predictions"]
        return encode([p for y in RESEARCH_YEARS for p in rows[str(y)]])
    pairs={}
    @lru_cache(None)
    def pair(a,b):
        st,parts=structural(tasks[a]["model"]["structure"],tasks[b]["model"]["structure"])
        distances=[rule_difference(vectors(a,i),vectors(b,i)) for i in range(12)]
        pred=math.fsum(distances)/12
        value=model_originality(st,pred)
        pairs[a+":"+b]={"structure":st,"classes":parts,"rules":distances,"prediction":pred,"distance":value}
        return value
    reselect=count==1 and layout["round"]>=PARENT_RESELECTION_START
    stability=lambda e:e["stability"]
    diversity=lambda a,b:pair(*sorted((model_id(a),model_id(b))))
    if reselect:
        new=reselect_parent_models(entries,model_id,stability,diversity,expected_models=len(layout["models"]))
    else:
        new=update_heat_parents(layout["round"],fresh,entries,model_id,stability,diversity)
    retained={model_id(p) for role in ROLES for p in new[role]}
    active=active_slot(layout["round"],plan["parents"])
    retired=deepcopy(plan["retired"])
    heat=heat_for_round(layout["round"],count==1)
    for role in ROLES:
        for i in range(count):
            if i!=active:
                if model_id(new[role][i])!=model_id(plan["parents"][role][i]):raise ValueError("other heat parent changed")
                # Preserve inactive parent records exactly.
                new[role][i]=deepcopy(plan["parents"][role][i])
        dropped=(model_id(fresh[role][active]) not in retained if reselect
                 else model_id(fresh[role][active])!=model_id(new[role][active]))
        if dropped:
            retired[heat].append({"retiredAt":layout["round"],"role":role,"parent":fresh[role][active]})
    ref=evaluate_record(incumbent,years)
    checks={"researchImprovement":winner["researchScore"]>ref["researchScore"],
            "checkImprovement":winner["validationScore"]>ref["validationScore"]}
    result.update({"version":VERSION,"ranked":entries,"selected":winner,"parents":new,"retired":retired,
                   "pairEvidence":pairs,"workerCount":len(workers),"candidateModelCount":len(layout["models"]),
                   "raceCounts":{y:len(ids) for y,ids in coverage.items()},"snapshot":snapshot,
                   "adoption":{"id":winner["id"],"incumbentId":ref["id"],"checks":checks,
                               "qualified":all(checks.values()),"productionPromoted":False},
                   "incumbent":ref,"incumbentProvenance":control["provenance"],
                   "planDigest":fingerprint(plan)})
    return result
