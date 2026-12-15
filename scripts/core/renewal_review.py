"""Conservative common-bank review using full research-only score inputs.

Screen all portable local rules by local gain over the weakest shared
updated rule, then verify at most one candidate on every candidate model.
No extra model fit, no judgment-period data and no extra research slots.
"""
from .renewal_layout import RESEARCH_YEARS,fingerprint,period_research_score
from .renewal_boundary import MIN_GAIN
import math

def review_candidate(shared,bank,mids,update_count=8):
    mids=set(mids)
    if len(mids)!=9:raise ValueError("nine candidate models required")
    def score(row):return period_research_score(row["yearly"],RESEARCH_YEARS)
    candidates=[bank[fingerprint(r)] for r in shared[-update_count:]]
    if any(set(item["scores"])!=mids for item in candidates):raise ValueError("missing updated common evidence")
    weakest=min(enumerate(candidates),key=lambda x:(math.fsum(score(x[1]["scores"][m]) for m in sorted(mids))/9,x[0]))[1]
    common={fingerprint(r) for r in shared}
    choices=[]
    for key,item in bank.items():
        if key in common or not item.get("individual") or set(item["rule"])!={"winWeight","winCap","triCap"}:continue
        gains=[score(r)-score(weakest["scores"][mid]) for mid,r in item["scores"].items()]
        if gains and max(gains)>=MIN_GAIN:choices.append((max(gains),key))
    return max(choices)[1] if choices else None

def verify_inputs(inputs,coverage):
    if set(inputs)!={str(y) for y in RESEARCH_YEARS}:raise ValueError("missing research score inputs")
    for y,rows in inputs.items():
        if [r[0] for r in rows]!=coverage[y]:raise ValueError("review race order mismatch")
        for _,names,w,p,m,n in rows:
            if (len(names)<3 or len(set(names))!=len(names) or any(type(k) is not int or not 1<=k<=63 for k in names)
                or type(n) is not int or not 1<=n<=len(names)-2 or any(len(v)!=len(names) or any(not isinstance(x,(int,float)) or not math.isfinite(x) or x<0 for x in v) or sum(v)<=0 for v in (w,p,m))):
                raise ValueError("invalid portable score inputs")

def complete_review(plan,shared,bank,by_model,coverage,snapshot):
    """Fill only missing nine-model comparisons for the screened rule."""
    mids=[m["modelIdentity"] for m in plan["layout"]["models"]]
    for mid in mids:verify_inputs(by_model[mid]["reviewInputs"],coverage)
    key=review_candidate(shared,bank,mids,len(plan['updated']))
    if key is None:return None
    item=bank[key];rule=item["rule"]
    import continuous_lab as lab
    import logic_lab as old
    from .renewal_rules import evaluate_portable
    from .renewal_generation import theory_id
    results={}
    for y in RESEARCH_YEARS:
        races=[r for d in lab.read_year(plan["sourceCommit"],y) for r in d["races"] if not lab.excluded(r)]
        if [str(r["raceId"]) for r in races]!=coverage[str(y)]:raise ValueError("review settlement coverage mismatch")
        results[str(y)]=[r["result"] for r in races]
    for mid in mids:
        if mid in item["scores"]:continue
        totals={}
        for y,rows in by_model[mid]["reviewInputs"].items():
            t=old.bucket()
            for (_,names,w,p,m,n),result in zip(rows,results[y],strict=True):
                pick=evaluate_portable(names,w,p,m,n,[rule])[0]
                old.add(t,pick,result)
            totals[y]=t
        item["scores"][mid]={"id":theory_id(plan["tasks"][mid]["model"],rule),"snapshot":snapshot,"yearly":totals}
    return key
