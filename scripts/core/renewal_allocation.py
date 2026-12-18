"""Research-only sources for variable cultivation and ranked rule evolution."""
from .renewal_generation import model_id
from .renewal_rule_policy import rule_id
from .renewal_layout import ROLES,CULTIVATION_START,ranked_rule_counts
from .renewal_cultivation import cultivation_sources

def next_sources(round_no,parents,previous_bank,boundary):
    if boundary["round"]!=round_no-1 or len(previous_bank)!=12:
        raise ValueError("verified preceding allocation required")
    occupied={model_id(p) for role in ROLES for p in parents[role]}
    rows=sorted(boundary["ranked"],key=lambda e:(-e["researchScore"],e["id"]))
    cultivation=[];seen=set()
    for row in rows:
        if row["group"] not in ("cultivate","explore"):continue
        key=model_id(row)
        if key in occupied or key in seen:continue
        cultivation.append(row);seen.add(key)
        if len(cultivation)==2:break
    if round_no>=CULTIVATION_START:
        cultivation=cultivation_sources(round_no,parents,boundary)
    bank={rule_id(r):r for r in previous_bank}
    previous_count=ranked_rule_counts(round_no-1)[1]
    next_count=ranked_rule_counts(round_no)[1]
    ranking=boundary["parentRules"].get("rankedRuleIds")
    if ranking is None:
        retained=set(boundary["parentRules"]["parentIds"].values())
        scores={}
        for row in rows:scores[row["ruleId"]]=max(scores.get(row["ruleId"],float("-inf")),row["researchScore"])
        if set(scores)!=set(bank):raise ValueError("incomplete previous rule scores")
        ranking=sorted(scores,key=lambda k:(-scores[k],k not in retained,k))[:previous_count]
    if len(ranking)!=previous_count or len(set(ranking))!=previous_count or not set(ranking)<=set(bank):
        raise ValueError("invalid verified ranked rules")
    return cultivation,[bank[k] for k in ranking[:next_count]]
