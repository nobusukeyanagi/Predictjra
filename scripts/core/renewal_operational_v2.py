"""Versioned v2 operational plan adapter. No production I/O or activation."""
from copy import deepcopy
from .renewal_layout import fingerprint, ROLES, RESEARCH_YEARS, heat_for_round,parent_slot_count,ranked_rule_counts
from .renewal_rule_state_v2 import inputs, validate_state, advance
from .renewal_rule_round_v2 import model_slots, actual_bank, build_layout
from .renewal_rule_boundary_v2 import make_tasks, finalize

VERSION="renewal-round-v2"

def seal(payload,rule_state,*,code_commit,started_at=None):
    p={**deepcopy(payload),"version":VERSION,"round":payload["layout"]["round"],
       "sourceCommit":payload["source"],"rawCommit":payload["raw"],
       "ruleStateBefore":deepcopy(rule_state),"reviewPortable":False,
       "codeCommit":code_commit,"startedAt":started_at}
    p["identity"]=fingerprint(p)
    validate_plan(p)
    return p

def validate_plan(p):
    if p["version"]!=VERSION or p["identity"]!=fingerprint({k:v for k,v in p.items() if k!="identity"}):
        raise ValueError("v2 plan checksum mismatch")
    n=p["round"];layout=p["layout"]
    single=parent_slot_count(p["parents"])==1
    if single!=(set(p["ruleStateBefore"]["heats"])=={"A"}) or set(p["retired"])!=({"A"} if single else {"A","B","C"}):
        raise ValueError("inconsistent parent and rule lineage")
    if n!=layout["round"] or heat_for_round(n,single)!=layout["heat"] or p["reviewPortable"] is not False:
        raise ValueError("v2 plan layout mismatch")
    if p["sourceCommit"]!=p["source"] or p["rawCommit"]!=p["raw"] or p["productionPromoted"] is not False:
        raise ValueError("v2 source mismatch")
    years=p["years"]
    if tuple(y for y in years if y<2025)!=RESEARCH_YEARS or years!=sorted(set(years)) or not any(y>=2025 for y in years):
        raise ValueError("v2 period mismatch")
    prior=inputs(p["ruleStateBefore"],n)
    if prior["parents"]!=p["seedParents"]["parents"]:
        raise ValueError("v2 seed mismatch")
    from .renewal_rule_policy import rule_id
    if p["seedParents"]["parentIds"]!={r:rule_id(prior["parents"][r]) for r in ROLES}:
        raise ValueError("v2 parent identities mismatch")
    ranked=p.get("rankedRuleIds")
    retained_count,evolved_count,_=ranked_rule_counts(n) if ranked is not None else (3,3,3)
    if ranked is not None:
        if not single or len(ranked)!=evolved_count or len(set(ranked))!=evolved_count or not set(ranked)<={rule_id(r) for r in prior["previous"]}:
            raise ValueError("invalid ranked rule sources")
        if [r["id"] for r in layout["ruleBank"][:retained_count]]!=ranked[:retained_count] or [r.get("parentRuleId") for r in layout["ruleBank"][retained_count:retained_count+evolved_count]]!=ranked:
            raise ValueError("ranked rule lineage mismatch")
    elif [r["id"] for r in layout["ruleBank"][:3]]!=[p["seedParents"]["parentIds"][r] for r in ROLES]:
        raise ValueError("v2 retained rules mismatch")
    if {r["id"] for r in layout["ruleBank"][retained_count:]} & {rule_id(r) for r in prior["previous"]}:
        raise ValueError("v2 previous rule repeated")
    if build_layout(n,[{k:v for k,v in m.items() if k!="theories"} for m in layout["models"]],layout["ruleBank"],single=single)!=layout:
        raise ValueError("v2 rebuilt layout mismatch")
    tasks,refs=make_tasks(layout,p["parents"])
    if tasks!=p["tasks"] or refs!=p["parentRefs"] or list(tasks)!=p["taskOrder"]:
        raise ValueError("v2 task mismatch")
    return p

def make_plan(round_no,parents,*,rule_state,source_commit,raw_commit,years,runtime,incumbent_event,root,cache,
              seen_models=(),seen_theories=(),retired=None,code_commit=None,started_at=None,allocation_previous=None):
    prior=inputs(rule_state,round_no)
    from .renewal_rule_policy import rule_id
    ranked=None;cultivation=None
    if allocation_previous is not None:
        from .renewal_allocation import next_sources
        cultivation,ranked=next_sources(round_no,parents,prior["previous"],allocation_previous)
    models=model_slots(round_no,parents,seen_models=seen_models,seen_theories=seen_theories,retired=retired,cultivation=cultivation)
    bank,evidence=actual_bank(round_no,models,prior["parents"],prior["previous"],source=source_commit,
                              raw=raw_commit,root=root,cache=cache,ranked=ranked)
    single=parent_slot_count(parents)==1
    layout=build_layout(round_no,models,bank,single=single)
    tasks,refs=make_tasks(layout,parents)
    payload={"layout":layout,"source":source_commit,"raw":raw_commit,"years":list(years),
             "runtime":runtime,"incumbentEvent":deepcopy(incumbent_event),"parents":deepcopy(parents),
             "retired":deepcopy(retired or ({"A":[]} if single else {"A":[],"B":[],"C":[]})),"tasks":tasks,"parentRefs":refs,
             "taskOrder":list(tasks),"seedParents":{"parents":prior["parents"],"parentIds":{r:rule_id(prior["parents"][r]) for r in ROLES}},
             "generationEvidence":evidence,"productionPromoted":False}
    if ranked is not None:payload["rankedRuleIds"]=[rule_id(r) for r in ranked]
    return seal(payload,rule_state,code_commit=code_commit,started_at=started_at)

def merge(plan,envelopes,control):
    validate_plan(plan)
    workers={}
    for env in envelopes:
        if env["planIdentity"]!=plan["identity"]:
            raise ValueError("stale v2 worker")
        r=env["result"];mid=r["modelId"]
        if mid in workers:raise ValueError("duplicate v2 worker")
        workers[mid]=r
    result=finalize(plan,workers,control)
    result["planIdentity"]=plan["identity"]
    return result

def with_replay(plan,result,proof):
    validate_plan(plan)
    if result["planIdentity"]!=plan["identity"] or result["planDigest"]!=fingerprint(plan):
        raise ValueError("v2 boundary plan mismatch")
    result={**deepcopy(result),"independentReplay":deepcopy(proof)}
    # This is a proposal only. The canonical handoff independently checks
    # the existing adoption gate and refuses unresolved qualified candidates.
    result["ruleState"]=advance(plan["ruleStateBefore"],plan,result,allow_qualified=True)
    return result

def check_handoff(plan,result):
    validate_plan(plan)
    if result["ruleState"]!=advance(plan["ruleStateBefore"],plan,result,allow_qualified=True):
        raise ValueError("invalid v2 next rule state")

def single_inputs(args,round_no,start):
    """Preserve A's exact confirmed models, rules and retired settings."""
    if type(start) is not int or start!=281 or round_no<start:
        raise ValueError("invalid single-lineage cutover")
    p=args["parents"];rs=validate_state(args["rule_state"])
    if rs["nextRound"]!=round_no:raise ValueError("wrong rule state round")
    if parent_slot_count(p)==1:
        if set(rs["heats"])!={"A"} or set(args["retired"])!={"A"}:raise ValueError("invalid single-lineage state")
        return deepcopy(args)
    if round_no!=start or set(rs["heats"])!={"A","B","C"} or rs["heats"]["A"]["round"]!=279:
        raise ValueError("single-lineage migration must use confirmed R280 boundary")
    result={"parents":{r:[deepcopy(p[r][0])] for r in ROLES},
            "retired":{"A":deepcopy(args["retired"]["A"])},
            "rule_state":{**deepcopy(rs),"heats":{"A":deepcopy(rs["heats"]["A"])}}}
    validate_state(result["rule_state"])
    return result

def next_inputs(round_no,previous):
    state=validate_state(previous["ruleState"])
    if previous["round"]!=round_no-1 or state["nextRound"]!=round_no:
        raise ValueError("wrong v2 next round")
    return {"parents":deepcopy(previous["parents"]),"retired":deepcopy(previous["retired"]),
            "rule_state":deepcopy(state)}
