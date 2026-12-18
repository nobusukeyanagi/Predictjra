"""Public v2 rule summaries, sourced only from verified state and boundaries."""
from .renewal_layout import ROLES,HEATS
from .renewal_rule_state_v2 import validate_state
from .renewal_rule_policy import rule_id

def public_parent_rules(state,metrics_by_heat=None):
    validate_state(state)
    metrics_by_heat=metrics_by_heat or {}
    output={}
    for heat in state['heats']:
        row=state["heats"][heat]
        selection=metrics_by_heat.get(heat) or {}
        # Metrics are from the same completed heat snapshot only.
        metrics=selection.get("metrics",{}) if selection.get("parentIds")==row["parentIds"] else {}
        ids=[r["id"] for r in row["previousBank"]]
        numbered=all("group" in r for r in row["previousBank"]) and len(ids)==12
        output[heat]={}
        for role in ROLES:
            key=row["parentIds"][role]
            values=metrics.get(key,{})
            # Initial seed rules have no official shared-bank slot number.
            label=f'R{row["round"]}-L{ids.index(key)+1:02d}' if numbered else key[:8]
            output[heat][role]={"id":key,"label":label,"metric":values.get("selectedMetric"),
                                "sourceRound":row["round"]}
    return output

def candidate_slots(plan):
    if plan.get("ruleMode")!="shared-v2":return {}
    if plan.get("allocation") in ("3321-264","3351-264","3351-156"):
        slots=plan["candidateSlots"]
        if set(slots)!=set(plan["specs"]) or len(slots)!=(144 if plan["allocation"] in ("3351-264","3351-156") else 108):raise ValueError("invalid allocation slots")
        return slots
    bank=plan["ruleBank"];keys=list(plan["specs"])
    if len(keys)!=108 or len(bank)!=12:raise ValueError("invalid public v2 plan")
    return {key:{"ruleGroup":bank[(i%36)//3]["group"],"ruleSlot":(i%36)//3+1,
                 "modelRole":ROLES[i%3]} for i,key in enumerate(keys)}
