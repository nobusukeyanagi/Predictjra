"""Research-only round-boundary decisions, with no canonical state writes.

Selection, parent replacement, shared rule review and adoption qualification
are separate decisions, all based on the same immutable evaluation snapshot.
A qualified result is not a production adoption; replay and activation remain
the responsibility of the existing promotion gate.
"""
from copy import deepcopy
import math
from .renewal_layout import (ROLES,RESEARCH_YEARS,heat_for_round,period_research_score,
                            five_year_stability,update_heat_parents,fingerprint)
from .renewal_generation import model_id,theory_id
from .renewal_rules import common_rules,INITIAL_UPDATED_RULES

VERSION="renewal-boundary-v1"
# Conservative initial threshold: a portable individual rule must beat the
# weakest updated common rule on at least two thirds of all nine models,
# improve the equal-model mean by >= 0.5 percentage points, and not be worse
# on any model by more than 2 points. No judgment-year input.
MIN_WINS=6
MIN_GAIN=.5
MAX_LOSS=2.

def validate_record(record,years,counts,snapshot):
    if record.get("snapshot")!=snapshot or set(record["yearly"])!={str(y) for y in years}:
        raise ValueError("different evaluation snapshot or incomplete years")
    for y in years:
        row=record["yearly"][str(y)]
        if row["n"]!=counts[str(y)]:raise ValueError("unmatched race coverage")
        period_research_score(record["yearly"],[y])

def evaluate_record(record,years):
    dev=list(RESEARCH_YEARS)
    check=[y for y in years if y>=2025]
    if not check:raise ValueError("judgment period missing")
    return {**deepcopy(record),"researchScore":period_research_score(record["yearly"],dev),
            "stability":five_year_stability(record["yearly"]),
            "validationScore":period_research_score(record["yearly"],check)}

def review_common(updated,model_ids,rows,counts,snapshot):
    """Review portable local rules only when all nine models were evaluated.

    rows: rule fingerprint -> {rule, scores: model id -> research-only
    record}. Each record is checked against snapshot and annual race counts.
    No untested candidate is promoted; absence of evidence retains the bank.
    """
    shared=common_rules(updated)
    mids=set(model_ids)
    if len(mids)!=9:raise ValueError("nine distinct models required")
    def values(item):
        scores=item["scores"]
        if set(scores)!=mids:return None
        result={}
        for m,row in scores.items():
            validate_record(row,RESEARCH_YEARS,counts,snapshot)
            result[m]=period_research_score(row["yearly"],RESEARCH_YEARS)
        return result
    def mean(v):return math.fsum(v[m] for m in sorted(mids))/9
    ranked=[]
    for i,r in enumerate(shared[-len(updated):]):
        k=fingerprint(r)
        item=rows.get(k)
        if not item or item["rule"]!=r:return {"updated":deepcopy(list(updated)),"replacement":None,"reason":"missing-common-evidence"}
        vals=values(item)
        if vals is None:return {"updated":deepcopy(list(updated)),"replacement":None,"reason":"missing-common-evidence"}
        ranked.append((mean(vals),i,k,vals))
    _,slot,old_id,baseline=min(ranked,key=lambda x:(x[0],x[1]))
    shared_ids={fingerprint(r) for r in shared}
    winners=[]
    for key,item in sorted(rows.items()):
        if key in shared_ids or not item.get("individual"):continue
        r=item["rule"]
        if fingerprint(r)!=key or set(r)!={"winWeight","winCap","triCap"}:continue
        proposed=list(updated);proposed[slot]=r
        common_rules(proposed)
        vals=values(item)
        if vals is None:continue
        gaps=[vals[m]-baseline[m] for m in sorted(mids)]
        wins=sum(g>0 for g in gaps);gain=math.fsum(gaps)/9
        if wins>=MIN_WINS and gain>=MIN_GAIN and min(gaps)>=-MAX_LOSS:
            winners.append((gain,wins,key,r,min(gaps)))
    if not winners:return {"updated":deepcopy(list(updated)),"replacement":None,"reason":"no-verified-improvement"}
    gain,wins,key,r,loss=max(winners,key=lambda x:(x[0],x[1],x[2]))
    result=deepcopy(list(updated));result[slot]=deepcopy(r)
    return {"updated":result,"replacement":{"slot":slot,"old":old_id,"new":key,
            "meanGain":gain,"improvedModels":wins,"minimumGain":loss},"reason":"verified-improvement"}

def finalize(layout,records,parents,parent_records,incumbent,*,years,counts,snapshot,diversity,
             updated=INITIAL_UPDATED_RULES,common_evidence=None,retired=None):
    """Pure finalization contract; caller supplies verified full predictions.

    Parent distances must use the old shared-rule version for this completed
    round. Updated shared rules become effective only for the next round.
    Parent/control evaluations must use the same data snapshot as candidates.
    """
    years=tuple(years)
    if tuple(y for y in years if y<2025)!=RESEARCH_YEARS or tuple(sorted(set(years)))!=years or not any(y>=2025 for y in years):
        raise ValueError("invalid research or judgment years")
    if set(counts)!={str(y) for y in years} or not all(type(n) is int and n>0 for n in counts.values()):
        raise ValueError("invalid annual coverage")
    n=layout["round"];heat=heat_for_round(n)
    if heat!=layout["heat"] or layout["commonRuleVersion"]!=fingerprint(common_rules(updated)):
        raise ValueError("inconsistent heat or common rule bank")
    expected={}
    for m in layout["models"]:
        for t in m["theories"]:
            if t["id"] in expected or t["id"]!=theory_id(m["model"],t["policy"]):raise ValueError("invalid theory identity")
            expected[t["id"]]=(m,t)
    if len(expected)!=108 or len(layout["models"])!=9 or set(records)!=set(expected):
        raise ValueError("all 108 theory results required")
    ranked=[]
    for tid,(m,t) in expected.items():
        r=records[tid]
        validate_record(r,years,counts,snapshot)
        if r["id"]!=tid:raise ValueError("wrong theory result")
        e=evaluate_record(r,years)
        # Model identity and rule are derived from the immutable layout, not
        # from worker metadata. A candidate's best rule follows its model.
        model=deepcopy(m["model"])
        e.update({"id":tid,"modelId":model_id(model),"structure":model["structure"],
                  "spec":model["spec"],"bestRule":deepcopy(t["policy"]),
                  "group":m["group"],"role":m["role"]})
        ranked.append(e)
    ranked.sort(key=lambda e:(-e["researchScore"],e["id"]))
    winner=ranked[0]
    validate_record(incumbent,years,counts,snapshot)
    ref=evaluate_record(incumbent,years)
    checks={"researchImprovement":winner["researchScore"]>ref["researchScore"],
            "checkImprovement":winner["validationScore"]>ref["validationScore"]}
    decision={"id":winner["id"],"incumbentId":ref["id"],"checks":checks,
              "qualified":all(checks.values()),"productionPromoted":False}
    fresh={}
    for role in ROLES:
        fresh[role]=[]
        for p in parents[role]:
            key=model_id(p)
            r=parent_records[key]
            validate_record(r,years,counts,snapshot)
            if r["id"]!=p["id"]:raise ValueError("parent representative mismatch")
            fresh[role].append({**deepcopy(p),**evaluate_record(r,years),
                                "modelId":key,"structure":deepcopy(p["structure"]),
                                "spec":deepcopy(p["spec"]),"bestRule":deepcopy(p.get("bestRule"))} if p.get("bestRule") else
                               {**deepcopy(p),**evaluate_record(r,years),"modelId":key,
                                "structure":deepcopy(p["structure"]),"spec":deepcopy(p["spec"])})
    new_parents=update_heat_parents(n,fresh,ranked,model_id,lambda e:e["stability"],diversity)
    # Keep retired models within the heat which owned them. Never restore
    # directly or add extra research slots.
    archive=deepcopy(retired or {"A":[],"B":[],"C":[]})
    slot=(n-201)%3
    for role in ROLES:
        before=fresh[role][slot];after=new_parents[role][slot]
        if model_id(before)!=model_id(after):
            archive[heat].append({"retiredAt":n,"role":role,"parent":before})
    review=review_common(updated,[m["modelIdentity"] for m in layout["models"]],
                         common_evidence or {},{str(y):counts[str(y)] for y in RESEARCH_YEARS},snapshot)
    # The output is a proposed immutable boundary snapshot. Actual persistence
    # and promotion are intentionally absent from this pure function.
    return {"version":VERSION,"round":n,"heat":heat,"snapshot":snapshot,
            "ranked":ranked,"selected":winner,"adoption":decision,"parents":new_parents,
            "retired":archive,"commonReview":review,
            "nextCommonVersion":fingerprint(common_rules(review["updated"]))}
