"""V2 rule handoff, isolated from the canonical research store.

A heat's parent rules and previous bank advance together after verified replay.
A staged envelope is retryable; never overwrite a conflicting transaction.
The operational coordinator must separately commit model/adoption/report state.
"""
from copy import deepcopy
from pathlib import Path
import re
from .renewal_layout import ROLES, heat_for_round, fingerprint, ranked_rule_counts
from .renewal_rule_policy import rule_id
from .renewal_envelope import read_envelope, write_envelope

VERSION = "renewal-rule-state-v2"
HEATS = ("A", "B", "C")

def rule_snapshot(round_no, selection, bank):
    parents = selection["parents"]
    ids = selection["parentIds"]
    if set(parents) != set(ROLES) or set(ids) != set(ROLES):
        raise ValueError("missing parent roles")
    if any(rule_id(parents[r]) != ids[r] for r in ROLES) or len(set(ids.values())) != 3:
        raise ValueError("invalid parent rules")
    keys = [rule_id(r["rule"]) for r in bank]
    if len(keys) < 3 or len(set(keys)) != len(keys) or any(r["id"] != k for r,k in zip(bank,keys)):
        raise ValueError("invalid previous rule bank")
    if not set(ids.values()) <= set(keys):
        raise ValueError("parent not in previous bank")
    return {"round":round_no,"parentRules":deepcopy(parents),"parentIds":deepcopy(ids),
            "previousBank":deepcopy(bank)}

def validate_state(state):
    keys=set(state["heats"])
    if state["version"] != VERSION or keys not in (set(HEATS),{"A"}):
        raise ValueError("invalid rule state")
    single=keys=={"A"}
    n = state["nextRound"]
    for heat, item in state["heats"].items():
        prev = item["round"]
        if heat_for_round(prev,single) != heat or not n-3 <= prev < n:
            raise ValueError("stale heat state")
        if single and prev!=n-1 and not (n==281 and prev==279):
            raise ValueError("single-lineage rule state is not consecutive")
        if rule_snapshot(prev,{"parents":item["parentRules"],"parentIds":item["parentIds"]},
                         item["previousBank"]) != item:
            raise ValueError("invalid heat snapshot")
    return state

def initialize(next_round, seeds):
    return validate_state({"version":VERSION,"nextRound":next_round,"heats":deepcopy(seeds)})

def inputs(state, round_no):
    validate_state(state)
    if state["nextRound"] != round_no:
        raise ValueError("wrong round")
    row = state["heats"][heat_for_round(round_no,set(state["heats"])=={"A"})]
    return {"parents":deepcopy(row["parentRules"]),"previous":[deepcopy(r["rule"]) for r in row["previousBank"]]}

def advance(state, plan, result, *, allow_qualified=False):
    validate_state(state)
    layout = plan["layout"]
    n = layout["round"]
    single=set(state["heats"])=={"A"}
    heat = heat_for_round(n,single)
    if n != state["nextRound"] or layout["heat"] != heat or result["round"] != n or result["heat"] != heat:
        raise ValueError("round mismatch")
    prior = state["heats"][heat]
    if plan["seedParents"]["parentIds"] != prior["parentIds"]:
        raise ValueError("wrong seed parents")
    if any(rule_id(plan["seedParents"]["parents"][r]) != prior["parentIds"][r] for r in ROLES):
        raise ValueError("wrong seed parent rules")
    from .renewal_rule_round_v2 import build_layout
    rebuilt = build_layout(n,[{k:v for k,v in m.items() if k!="theories"} for m in layout["models"]],layout["ruleBank"],single=single)
    if rebuilt != layout or result["planDigest"] != fingerprint(plan):
        raise ValueError("plan mismatch")
    ranked=plan.get("rankedRuleIds")
    retained_count=ranked_rule_counts(n)[0] if ranked is not None else 3
    retained = layout["ruleBank"][:retained_count]
    if [r["id"] for r in retained] != (ranked[:retained_count] if ranked is not None else [prior["parentIds"][r] for r in ROLES]):
        raise ValueError("retained rule mismatch")
    old_ids = {r["id"] for r in prior["previousBank"]}
    if any(r["id"] in old_ids for r in layout["ruleBank"][retained_count:]):
        raise ValueError("duplicate previous rule")
    expected = {t["id"]:t for m in layout["models"] for t in m["theories"]}
    ranked = result["ranked"]
    if result["candidateCount"] != layout["theoryCount"] or len(ranked) != layout["theoryCount"] or {r["id"] for r in ranked} != set(expected):
        raise ValueError("incomplete research")
    if any(r["number"] != expected[r["id"]]["number"] or r["ruleId"] != expected[r["id"]]["ruleId"] for r in ranked):
        raise ValueError("theory metadata mismatch")
    winner = result["selected"]
    proof = result["independentReplay"]
    counts = result["raceCounts"]
    if (winner != ranked[0] or proof["id"] != winner["id"] or proof["yearly"] != winner["yearly"]
        or proof["exactPicksVerified"] != sum(counts.values()) or set(proof["predictionFingerprints"]) != set(counts)
        or any(p["races"] != counts[y] or not re.fullmatch(r"[0-9a-f]{64}",p["sha256"]) for y,p in proof["predictionFingerprints"].items())
        or result["adoption"]["productionPromoted"] is not False):
        raise ValueError("unverified boundary")
    if set(counts) != {str(y) for y in plan["years"]} or any(type(v) is not int or v<=0 for v in counts.values()):
        raise ValueError("invalid coverage")
    # An isolated rule handoff cannot resolve a qualified adoption. The
    # operational coordinator must complete its separate adoption gate first.
    if result["adoption"]["qualified"] and not allow_qualified:
        raise ValueError("qualified adoption requires verified operational handoff")
    after = deepcopy(state)
    after["heats"][heat] = rule_snapshot(n,result["parentRules"],layout["ruleBank"])
    after["nextRound"] = n+1
    validate_state(after)
    return after

def stage(path, state, plan, result):
    path = Path(path)
    after = advance(state,plan,result)
    payload = {"version":VERSION,"before":fingerprint(state),"plan":fingerprint(plan),
               "boundary":fingerprint(result),"after":after}
    if path.exists():
        if read_envelope(path) != payload:
            raise ValueError("conflicting staged handoff")
    else:
        write_envelope(path,payload)
    return payload

def recover(path, state, plan, result):
    """Return the exact next state only after revalidating all evidence."""
    expected = {"version":VERSION,"before":fingerprint(state),"plan":fingerprint(plan),
                "boundary":fingerprint(result),"after":advance(state,plan,result)}
    if read_envelope(path) != expected:
        raise ValueError("stale or corrupt handoff")
    return deepcopy(expected["after"])
