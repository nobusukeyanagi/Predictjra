"""Prepare canonical-shaped renewal records, with no production or state writes.

A boundary is not an adoption. Require independent exact replay of its selected
theory, the exact incumbent control and true legacy baseline on the same dates.
Only a separately verified transaction may persist the returned records.
"""
from copy import deepcopy
import math,re
from .renewal_layout import fingerprint,RESEARCH_YEARS,GROUPS,period_research_score,CULTIVATION_START
from .research_metrics import research_score,ranked_for_research

VERSION="renewal-report-v1"
FIELDS=("n","win","tri","winStake","triStake","winHits","triHits","winCapped","triCapped")

def aggregate(yearly,years):
    return {k:sum(yearly[str(y)][k] for y in years) for k in FIELDS}

def check_yearly(yearly,years,counts):
    if set(yearly)!={str(y) for y in years}:raise ValueError("incomplete annual records")
    for y in years:
        r=yearly[str(y)]
        if r["n"]!=counts[str(y)] or any(type(r[k]) is not int or r[k]<0 for k in FIELDS):
            raise ValueError("invalid annual settlement")
        period_research_score(yearly,[y])

def prepare_records(plan,boundary,incumbent,baseline,proof):
    from .renewal_round import validate_plan
    from .renewal_generation import theory_id
    validate_plan(plan)
    n=plan["round"];years=plan["years"];dev=list(RESEARCH_YEARS);check=[y for y in years if y>=2025]
    if n!=boundary["round"] or plan["identity"]!=boundary["planIdentity"] or boundary["adoption"]["productionPromoted"]:
        raise ValueError("boundary provenance mismatch")
    counts=boundary["raceCounts"]
    if set(counts)!={str(y) for y in years} or not all(type(v) is int and v>0 for v in counts.values()):
        raise ValueError("invalid coverage")
    check_yearly(incumbent["yearly"],years,counts)
    check_yearly(baseline,years,counts)
    if incumbent["id"]!=boundary["adoption"]["incumbentId"]:raise ValueError("wrong incumbent")
    selected=boundary["selected"]
    if (proof["planIdentity"]!=plan["identity"] or proof["boundaryDigest"]!=fingerprint(boundary)
        or proof["id"]!=selected["id"] or proof["modelId"]!=selected["modelId"]
        or proof["yearly"]!=selected["yearly"] or proof["exactPicksVerified"]!=sum(counts.values())
        or proof["productionPromoted"] is not False):
        raise ValueError("independent replay evidence mismatch")
    fps=proof["predictionFingerprints"]
    if set(fps)!=set(counts) or any(f["races"]!=counts[y] or not re.fullmatch(r"[a-f0-9]{64}",f["sha256"]) for y,f in fps.items()):
        raise ValueError("incomplete independent prediction evidence")
    specs={};categories={};models={}
    ordered=[(m,t) for m in plan["layout"]["models"] for t in m["theories"]]
    if plan.get("version")=="renewal-round-v2":
        from .renewal_operational_v2 import check_handoff
        check_handoff(plan,boundary)
        ordered.sort(key=lambda mt:mt[1]["number"])
    for m,t in ordered:
        model={k:deepcopy(m["model"][k]) for k in ("structure","spec")}
        tid=t["id"]
        if tid!=theory_id(model,t["policy"]) or tid in specs:raise ValueError("invalid theory id")
        specs[tid]={"family":"renewal","model":model,"rule":deepcopy(t["policy"])}
        categories[tid]=m["group"];models[tid]=m["modelIdentity"]
    quotas=plan["layout"].get("categoryCounts",{g:36 for g in GROUPS})
    expected=plan["layout"]["theoryCount"]
    if len(specs)!=expected or any(list(categories.values()).count(g)!=count for g,count in quotas.items()):
        raise ValueError("incorrect renewal quotas")
    ranked=[]
    for e in boundary["ranked"]:
        tid=e["id"];annual=deepcopy(e["yearly"])
        if categories[tid]!=e["group"] or models[tid]!=e["modelId"]:raise ValueError("theory metadata mismatch")
        check_yearly(annual,years,counts)
        row={"id":tid,"spec":specs[tid],"category":categories[tid],"origin":"renewal",
             "modelId":models[tid],"yearly":annual,"development":aggregate(annual,dev),
             "check":aggregate(annual,check),"score":e["researchScore"]}
        if not math.isclose(research_score(row),e["researchScore"],abs_tol=1e-9):
            raise ValueError("research score mismatch")
        if tid==selected["id"]:row["predictionFingerprints"]=deepcopy(fps)
        ranked.append(row)
    if len(ranked)!=expected or set(r["id"] for r in ranked)!=set(specs):raise ValueError("missing candidates")
    ranked=ranked_for_research({"ranked":ranked})
    if ranked[0]["id"]!=selected["id"]:raise ValueError("selected theory mismatch")
    ref={**deepcopy(incumbent),"development":aggregate(incumbent["yearly"],dev),"check":aggregate(incumbent["yearly"],check)}
    checks={"researchImprovement":period_research_score(selected["yearly"],dev)>period_research_score(ref["yearly"],dev),
            "checkImprovement":period_research_score(selected["yearly"],check)>period_research_score(ref["yearly"],check)}
    if checks!=boundary["adoption"]["checks"] or all(checks.values())!=boundary["adoption"]["qualified"]:
        raise ValueError("adoption gate mismatch")
    common={"version":VERSION,"round":n,"sourceCommit":plan["sourceCommit"],"rawCommit":plan["rawCommit"],
            "researchMode":VERSION,"developmentYears":dev,"checkYears":check,"planIdentity":plan["identity"],
            "researchManifest":{"version":2,"runtime":plan["runtime"],"years":years,"codeCommit":plan.get("codeCommit")}}
    public_plan={**common,"specs":specs,"categories":categories,"controls":[],"categoryCounts":quotas,"groupSize":12}
    report={**common,"candidateCount":expected,"ranked":ranked,"champion":ranked[0],"baseline":{"yearly":deepcopy(baseline),"development":aggregate(baseline,dev),"check":aggregate(baseline,check)},
            "controls":{ref["id"]:ref},"productionPromoted":False,"renewalBoundaryDigest":fingerprint(boundary),
            "renewalAdoption":deepcopy(boundary["adoption"])}
    if plan.get("version")=="renewal-round-v2":
        public_plan["ruleMode"]="shared-v2"
        report["ruleMode"]="shared-v2"
        public_plan["ruleBank"]=deepcopy(plan["layout"]["ruleBank"])
        if "rankedRuleIds" in plan:
            from .renewal_layout import RULE_ALLOCATION_START
            public_plan["allocation"]="3351-156" if n>=RULE_ALLOCATION_START else "3351-264" if n>=CULTIVATION_START else "3321-264"
            public_plan["candidateSlots"]={t["id"]:{"ruleGroup":t["ruleGroup"],"ruleRole":t["ruleRole"],"ruleLabel":{"maintain":"継承","improve":"進化","explore":"探索"}[t["ruleGroup"]]+t["ruleRole"],"modelRole":m["role"] if m["group"]!="explore" else None,"modelGroup":m["group"],"parentId":m["parentId"]} for m,t in ordered}
            report["allocation"]=public_plan["allocation"]
        report["parentRules"]=deepcopy(boundary["parentRules"])
        if len(plan["parents"]["score"])==1:
            public_plan["singleLineage"]=report["singleLineage"]=True
    return public_plan,report
