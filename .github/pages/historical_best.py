"""Comparable historical records from completed five-year research rounds only."""
from build_lab_dashboard import STORE,RENEWAL_FIRST_ROUND,compact,baselines,theory_numbers,total_score,ranked_for_research,load
import math

METRICS={"researchBest":"score","validationBest":"checkScore","overallBest":"totalScore"}

def update_best(best,entry):
    for key,metric in METRICS.items():
        value=entry["champion"].get(metric)
        if isinstance(value,(int,float)) and math.isfinite(value) and (best[key] is None or value>best[key]["champion"][metric]):
            best[key]=entry

def apply(data,store=STORE):
    comparison=data.get("comparison")
    if not comparison or not data.get("history"):return
    completed=[h["round"] for h in data["history"] if h["round"]>=RENEWAL_FIRST_ROUND]
    if not completed:return
    years=comparison["researchYears"]
    best=dict.fromkeys(METRICS)
    for n in completed:
        rp=store/"rounds"/str(n)
        report=load(rp/"report.json")
        plan=load(rp/"plan.json")
        if not report or not plan or report["round"]!=n or plan["round"]!=n:
            raise ValueError(f"missing completed historical report R{n}")
        if report.get("developmentYears")!=years:continue
        numbers=theory_numbers(n,plan)
        base=baselines(report,rp)
        controls=set(plan.get("controls",[]))
        check_years=[str(y) for y in report.get("checkYears",[])]
        for item in ranked_for_research(report):
            if item["id"] in controls:continue
            candidate=compact(item,numbers[item["id"]])
            candidate["totalScore"]=total_score(candidate,base)
            candidate["checkScore"]=total_score({"yearly":{y:candidate["yearly"].get(y) for y in check_years}})
            update_best(best,{"round":n,"champion":candidate,"baseline":base,"sourceCommit":report.get("sourceCommit")})
    comparison.update(best)
    comparison["historicalBestStartRound"]=RENEWAL_FIRST_ROUND
    print("PASS comparable historical best", {k:(v["champion"]["theoryNumber"],v["champion"][METRICS[k]]) if v else None for k,v in best.items()})
