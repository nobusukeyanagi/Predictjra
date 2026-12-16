"""Renewal round orchestration and checkpoint merge.

A plan is immutable and model workers are independent. The test entry point
uses a fictional cycle and temporary artifacts; canonical round persistence
and production activation are deliberately outside this module.
"""
from copy import deepcopy
from pathlib import Path
import gzip,json,math
from functools import lru_cache
from .renewal_generation import generate,model_id,theory_id,initial_rule
from .renewal_layout import fingerprint,RESEARCH_YEARS,ROLES,pair_originality
from .renewal_rules import common_rules,INITIAL_UPDATED_RULES
from .renewal_boundary import finalize,validate_record
from .renewal_worker import evaluate_model
from .renewal_envelope import read_envelope,write_envelope

VERSION="renewal-round-v1"

def make_plan(round_no,parents,*,source_commit,raw_commit,years,runtime,updated=INITIAL_UPDATED_RULES,seen_models=(),seen_theories=(),retired=None,pair_cache=None):
    layout=generate(round_no,parents,updated=updated,seen_models=seen_models,seen_theories=seen_theories,retired=retired)
    shared=common_rules(updated)
    tasks={}
    def task(model,rules):
        mid=model_id(model)
        t=tasks.setdefault(mid,{"model":deepcopy(model),"theories":{}})
        for r in rules:
            tid=theory_id(model,r)
            t["theories"][tid]={"id":tid,"policy":deepcopy(r)}
        return mid
    for m in layout["models"]:task(m["model"],[t["policy"] for t in m["theories"]])
    # Other heat parents are comparison controls only, not candidate models.
    # Their exact unchanged rule and shared rules are needed for distance
    # and representative comparisons. Cache hits avoid retraining them.
    parent_refs={}
    for role in ROLES:
        for p in parents[role]:
            r=initial_rule(p);mid=task(p,[*shared,r])
            parent_refs[mid]={"id":p["id"],"theory":theory_id(p,r)}
    for t in tasks.values():t["theories"]=list(t["theories"].values())
    p={"version":VERSION,"round":round_no,"sourceCommit":source_commit,"rawCommit":raw_commit,
       "years":list(years),"runtime":runtime,"parents":deepcopy(parents),"layout":layout,
       "updated":deepcopy(list(updated)),"tasks":tasks,"parentRefs":parent_refs,"reviewPortable":True,
       "retired":deepcopy(retired or {"A":[],"B":[],"C":[]}),"pairCache":deepcopy(pair_cache or {})}
    p["identity"]=fingerprint(p)
    return p

def validate_plan(plan):
    if plan.get("version")=="renewal-round-v2":
        from .renewal_operational_v2 import validate_plan as validate_v2
        return validate_v2(plan)
    if plan["version"]!=VERSION or fingerprint({k:v for k,v in plan.items() if k!="identity"})!=plan["identity"]:
        raise ValueError("plan checksum mismatch")
    if len(plan["layout"]["models"])!=9 or plan["layout"]["theoryCount"]!=108:
        raise ValueError("wrong candidate cardinality")

def worker(plan,mid,root,cache):
    from .research_runtime import identity
    validate_plan(plan)
    if identity(root)!=plan["runtime"]:raise ValueError("worker runtime mismatch")
    t=plan["tasks"][mid]
    payload=evaluate_model(t["model"],t["theories"],source_commit=plan["sourceCommit"],
                           raw_commit=plan["rawCommit"],years=plan["years"],root=root,cache=cache,
                           review=bool(plan.get("reviewPortable") and mid in {m["modelIdentity"] for m in plan["layout"]["models"]}))
    if payload["modelId"]!=mid:raise ValueError("worker model mismatch")
    return {"planIdentity":plan["identity"],"result":payload}

def merge(plan,envelopes,incumbent):
    if plan.get("version")=="renewal-round-v2":
        from .renewal_operational_v2 import merge as merge_v2
        return merge_v2(plan,envelopes,incumbent)
    # Reuse the tested vectorized pair distance from initial selection.
    from select_renewal_parents import encode,rule_difference,structural
    validate_plan(plan)
    by_model={};reference=None;snapshot=None
    for env in envelopes:
        if env["planIdentity"]!=plan["identity"]:raise ValueError("stale worker plan")
        r=env["result"];mid=r["modelId"]
        if mid in by_model or mid not in plan["tasks"]:raise ValueError("unexpected duplicate worker")
        if r["sourceCommit"]!=plan["sourceCommit"] or r["rawCommit"]!=plan["rawCommit"] or r["runtime"]!=plan["runtime"]:
            raise ValueError("different worker input")
        if reference is None:reference=r["coverage"];snapshot=r["snapshot"]
        if r["coverage"]!=reference or r["snapshot"]!=snapshot:raise ValueError("different race coverage or snapshot")
        expected={t["id"] for t in plan["tasks"][mid]["theories"]}
        if set(r["records"])!=expected:raise ValueError("incomplete worker records")
        counts={y:len(ids) for y,ids in reference.items()}
        for tid,row in r["records"].items():
            if row["id"]!=tid or row["coverage"]!=reference:raise ValueError("record identity mismatch")
            validate_record(row,plan["years"],counts,snapshot)
            if set(row["predictions"])!=set(reference) or any(len(row["predictions"][y])!=len(ids) for y,ids in reference.items()):
                raise ValueError("incomplete predictions")
        by_model[mid]=r
    if set(by_model)!=set(plan["tasks"]):raise ValueError("missing worker")
    if incumbent["sourceCommit"]!=plan["sourceCommit"] or incumbent["rawCommit"]!=plan["rawCommit"] or incumbent["coverage"]!=reference:
        raise ValueError("different incumbent evaluation input")
    control={**incumbent["record"],"snapshot":snapshot}
    validate_record(control,plan["years"],counts,snapshot)
    shared=common_rules(plan["updated"])
    candidate_records={};bank={}
    for m in plan["layout"]["models"]:
        mid=m["modelIdentity"];rows=by_model[mid]["records"]
        for t in m["theories"]:
            row=rows[t["id"]]
            # Keep only compact annual results in the final report. Complete
            # predictions remain in verified worker artifacts.
            candidate_records[t["id"]]={k:v for k,v in row.items() if k not in ("predictions","coverage")}
            rule=t["policy"]
            if "kind" not in rule:
                key=fingerprint(rule)
                item=bank.setdefault(key,{"rule":rule,"individual":t["kind"]=="specific","scores":{}})
                item["individual"]=item["individual"] or t["kind"]=="specific"
                item["scores"][mid]={"id":row["id"],"snapshot":snapshot,"yearly":{str(y):row["yearly"][str(y)] for y in RESEARCH_YEARS}}
    reviewed=None
    if plan.get("reviewPortable"):
        from .renewal_review import complete_review
        reviewed=complete_review(plan,shared,bank,by_model,reference,snapshot)
    parent_rows={}
    for mid,ref in plan["parentRefs"].items():
        r=by_model[mid]["records"][ref["theory"]]
        parent_rows[mid]={**{k:v for k,v in r.items() if k not in ("predictions","coverage")},"id":ref["id"]}
    @lru_cache(None)
    def vectors(mid,rule_index):
        model=plan["tasks"][mid]["model"]
        tid=theory_id(model,shared[rule_index])
        rows=by_model[mid]["records"][tid]["predictions"]
        return encode([p for y in RESEARCH_YEARS for p in rows[str(y)]])
    pair_evidence={}
    from .renewal_pair_cache import PairCache
    pair_cache=PairCache(snapshot,plan.get("pairCache"))
    @lru_cache(None)
    def pair(a,b):
        st,parts=structural(plan["tasks"][a]["model"]["structure"],plan["tasks"][b]["model"]["structure"])
        by_rule=[pair_cache.value(a,b,shared[i],lambda i=i:rule_difference(vectors(a,i),vectors(b,i))) for i in range(8)]
        pr=math.fsum(by_rule)/8
        val=pair_originality(st,pr)
        pair_evidence[a+":"+b]={"structure":st,"classes":parts,"rules":by_rule,"prediction":pr,"distance":val}
        return val
    result=finalize(plan["layout"],candidate_records,plan["parents"],parent_rows,control,
                    years=plan["years"],counts=counts,snapshot=snapshot,
                    diversity=lambda a,b:pair(*sorted((model_id(a),model_id(b)))),
                    updated=plan["updated"],common_evidence=bank,retired=plan["retired"])
    # The conservative shortlist is reviewed against all nine models.
    result["commonReview"]["reviewedRule"]=reviewed
    result.update({"planIdentity":plan["identity"],"workerCount":len(by_model),
                   "candidateModelCount":9,"raceCounts":counts,"pairEvidence":pair_evidence,
                   "pairCache":pair_cache.export(),"pairCacheHits":pair_cache.hits,
                   "incumbentProvenance":incumbent["provenance"],
                   "workerDigests":{m:fingerprint(r) for m,r in sorted(by_model.items())}})
    return result
