"""Conservative automatic promotion and rollback of fixed, tested theories.

No retrospective rewrite. Adoption uses completed research and validation
periods only. Post-adoption paired monitoring and rollback are retained.
"""
from __future__ import annotations
import hashlib,json,math
from copy import deepcopy
from datetime import datetime,timedelta,timezone
from pathlib import Path
import numpy as np
import settlement_rules as settlement

ROOT=Path(__file__).resolve().parents[1]
STORE=ROOT/"data/history_cache/continuous_lab"
GATE=STORE/"promotion"
CONFIG=GATE/"production.json"
VERSION="promotion-v1"
JST=timezone(timedelta(hours=9))
LEGACY={"id":"unified-d3-main-v1","spec":None}
METRICS=("winROI","triROI","winCappedROI","triCappedROI")
MAX_ANNUAL_DROP=10.
MIN_GAIN=5.

def lab():
    import continuous_lab
    return continuous_lab
def load(p,default=None):return lab().load(p,default)
def write(p,d):lab().write(p,d)
def now():return datetime.now(timezone.utc).isoformat()
def today():return datetime.now(JST).date().isoformat()
def digest():
    h=hashlib.sha256()
    for p in ("continuous_lab.py","theory_lab.py","single_win_d3.py","single_win_d2.py","logic_lab.py","promotion_gate.py"):
        h.update(p.encode());h.update((ROOT/"scripts"/p).read_bytes())
    return h.hexdigest()

def config():
    d=load(CONFIG,{"version":VERSION,"events":[]})
    if d.get("version")!=VERSION:raise ValueError("Invalid production gate version")
    return d

def active_for(day,cfg=None):
    c=cfg if cfg is not None else config()
    return next((e for e in reversed(c["events"]) if e["effectiveDate"]<=day),
                {"id":LEGACY["id"],"spec":None,"previous":None,"event":"initial"})

def effective_date(days):
    # Leave every already-published race unchanged, including pending ones.
    last=max([today(),*[d["date"] for d in days if d.get("races")]])
    return (datetime.fromisoformat(last).date()+timedelta(days=1)).isoformat()

def historical_gate(candidate,report,current):
    from build_lab_dashboard import compact,baselines,total_score
    base=baselines(report,lab().round_dir(report))
    cand=compact(candidate)
    incumbent=next((r for r in report["ranked"] if r["id"]==current["id"]),None)
    if incumbent is None:incumbent=report.get("controls",{}).get(current["id"])
    reference=base if current["id"]==LEGACY["id"] else (compact(incumbent)["yearly"] if incumbent else {})
    years=sorted({str(y) for y in report.get("developmentYears",[])+report.get("checkYears",[])} or set(base))
    check_years=[str(y) for y in report["checkYears"]]
    overall=total_score(cand,base) if set(base)==set(years) else None
    incumbent_score=total_score({"yearly":reference},base) if set(base)==set(years) else None
    def period(rows):
        return total_score({"yearly":{y:rows.get(y) for y in check_years}})
    check_score=period(cand["yearly"])
    incumbent_check=period(reference)
    research_years=sorted(str(y) for y in report.get("developmentYears",[]))
    research_majority=len(research_years)//2+1 if research_years else None
    overall_majority=len(years)//2+1 if years else None
    def better_years(period_years):
        if not period_years or not set(period_years)<=set(cand["yearly"]) or not set(period_years)<=set(reference):return None
        from build_lab_dashboard import mean_roi
        values=[mean_roi(cand["yearly"].get(y)) for y in period_years]
        refs=[mean_roi(reference.get(y)) for y in period_years]
        if any(v is None for v in values+refs):return None
        return sum(v>r for v,r in zip(values,refs))
    research_wins=better_years(research_years)
    overall_wins=better_years(years)
    def annual_min(kind):
        metric=kind+"ROI"
        if not years or set(cand["yearly"])!=set(years):return None
        vals=[(cand["yearly"].get(y) or {}).get(metric) for y in years]
        if not all(isinstance(v,(int,float)) and math.isfinite(v) for v in vals):return None
        return min(vals)
    win_min=annual_min("win")
    tri_min=annual_min("tri")
    checks={"checkImprovement":check_score>incumbent_check if check_score is not None and incumbent_check is not None else None,
            "researchMajority":research_wins>=research_majority if research_wins is not None and research_majority is not None else None,
            "overallMajority":overall_wins>=overall_majority if overall_wins is not None and overall_majority is not None else None,
            "winMinimum":win_min>=80 if win_min is not None else None,
            "triMinimum":tri_min>=80 if tri_min is not None else None}
    return {"passed":all(v is True for v in checks.values()),"checks":checks,
            "overallScore":overall,"incumbentScore":incumbent_score,"incumbentId":current["id"],
            "checkScore":check_score,"incumbentCheckScore":incumbent_check,
            "yearCount":len(years),"researchYearCount":len(research_years),
            "researchMajority":research_majority,"overallMajority":overall_majority,
            "researchWins":research_wins,"overallWins":overall_wins,
            "winMinimum":win_min,"triMinimum":tri_min,"minimumROI":80,"policy":"score-majority-v3"}


def paired(rows,seed=47,alpha=.01):
    """Cluster bootstrap on whole racing dates, accounting for unequal stakes."""
    if not rows:return {"dates":0,"races":0,"baseline":None,"candidate":None,"intervals":{}}
    a=lab().old.bucket();b=lab().old.bucket()
    for r in rows:
        for k in a:a[k]+=r["baseline"][k];b[k]+=r["candidate"][k]
    av={**a,**lab().old.ratios(a)};bv={**b,**lab().old.ratios(b)}
    arr=np.array([[r["baseline"][k] for k in ("win","tri","winStake","triStake")]+
                  [r["candidate"][k] for k in ("win","tri","winStake","triStake")] for r in rows],dtype=float)
    rng=np.random.default_rng(seed);draw=arr[rng.integers(0,len(rows),size=(12000,len(rows)))].sum(axis=1)
    diff=100*(draw[:,4:6]/np.maximum(draw[:,6:8],1)-draw[:,:2]/np.maximum(draw[:,2:4],1))
    intervals={}
    for i,m in enumerate(METRICS[:2]):
        intervals[m]={"delta":bv[m]-av[m],"lower":float(np.quantile(diff[:,i],alpha/2)),"upper":float(np.quantile(diff[:,i],1-alpha/2))}
    return {"dates":len(rows),"races":a["n"],"baseline":av,"candidate":bv,"intervals":intervals,"alpha":alpha}

def fitted_model(days,day,families):
    """Match annual 12-date refit schedule used by historical research."""
    mod=lab().Model(families);training=[];count=0;last=-12;fit_rows=None
    prior=[d for d in lab().live_complete(days) if d["date"]<day and d["date"][:4]==day[:4]]
    for i,d in enumerate(prior):
        if count>=lab().MIN_TRAIN and i-last>=12:fit_rows=list(training);last=i
        for r in d["races"]:
            if lab().excluded(r):continue
            training.extend(lab().features(d["date"],r,True));count+=1
    if count>=lab().MIN_TRAIN and len(prior)-last>=12:fit_rows=training
    if fit_rows:mod.fit(fit_rows)
    return mod

def predict(model,day,r,spec):
    rows=lab().features(day,r)
    n,danger=lab().original_pool(r)
    p=lab().choose(model.score(rows)[spec["family"]],danger,n,spec)
    allowed={int(x["horse_number"]) for x in rows}
    assert set(p["axes"]+p["opponents"])<=allowed
    settlement.main_horse(p)
    return p

def live_context(data,day):
    a=active_for(day)
    if not a.get("spec"):return None
    if a.get("codeDigest")!=digest():raise RuntimeError("Promoted theory code changed; manual validation required")
    prev=a.get("previous") or LEGACY
    if prev.get("spec") and prev.get("codeDigest")!=digest():raise RuntimeError("Previous theory code changed")
    families={a["spec"]["family"]}
    if prev.get("spec"):families.add(prev["spec"]["family"])
    return (a,prev,fitted_model(data["days"],day,families))

def apply_live(r,day,context):
    if not context:return
    if r.get("result") or (r.get("modelMeta") or {}).get("labProduction"):return
    a,prev,model=context;meta=r["modelMeta"]
    # Called after legacy unified selection; keep its original picks for audit.
    original=deepcopy(r["prediction"]);danger=list(r.get("danger") or [])
    previous=predict(model,day,r,prev["spec"]) if prev.get("spec") else original
    p=predict(model,day,r,a["spec"])
    record={"version":VERSION,"id":a["id"],"eventId":a["eventId"],
            "codeDigest":a["codeDigest"],"originalPrediction":original,
            "originalDanger":danger,"previousId":prev["id"],
            "previousPrediction":previous,"publishedAt":now()}
    meta["labProduction"]=record
    r["prediction"]=p;r["danger"]=list(p.get("excluded") or [])
    meta["singleWin"]=settlement.single_metadata(p)
    meta["singleWin"]["modelMode"]="promoted-theory"
    detail=meta.get("indexDetail")
    if detail:detail["prediction"]=deepcopy(p)
    settlement.normalize(r)
    assert r["winMain"]==p["axes"][0]

def new_event(cfg,chosen,previous,days,event,reason):
    e={"id":chosen["id"],"spec":chosen.get("spec"),"codeDigest":chosen.get("codeDigest"),
       "eventId":lab().sha([event,chosen["id"],now()])[:16],
       "effectiveDate":effective_date(days),"createdAt":now(),"event":event,"reason":reason,
       "previous":{"id":previous["id"],"spec":previous.get("spec"),"codeDigest":previous.get("codeDigest")}}
    cfg["events"].append(e);write(CONFIG,cfg)
    return e

def monitor(cfg,days):
    a=active_for(today(),cfg)
    if not a.get("spec") or a["event"]!="promote":return None
    rows=[]
    for d in lab().live_complete(days):
        x=lab().old.bucket();y=lab().old.bucket();complete=True
        for r in d["races"]:
            if lab().excluded(r):continue
            m=(r.get("modelMeta") or {}).get("labProduction") or {}
            if m.get("eventId")!=a["eventId"] or not m.get("previousPrediction"):complete=False;break
            lab().old.add(x,m["previousPrediction"],r["result"]);lab().old.add(y,r["prediction"],r["result"])
        if complete and x["n"]:rows.append({"baseline":x,"candidate":y})
    # Fixed 15-day blocks rather than repeatedly checking the same sample.
    blocks=len(rows)//15
    if not blocks:return {"dates":len(rows),"races":sum(x["baseline"]["n"] for x in rows)}
    # Evaluate completed blocks cumulatively; use stringent bound and only new block.
    rows=rows[:blocks*15];summary=paired(rows,seed=blocks+79,alpha=.005/(blocks*(blocks+1)))
    summary["blocks"]=blocks
    already=load(GATE/"monitor.json",{})
    if already.get("eventId")==a["eventId"] and already.get("blocks",0)>=blocks:return already
    summary["eventId"]=a["eventId"]
    if summary["races"]>=500 and any(v["delta"]<=-MIN_GAIN and v["upper"]<0 for v in summary["intervals"].values()):
        if not any(e["event"]=="rollback" and e.get("reason",{}).get("eventId")==a["eventId"] for e in cfg["events"]):
            new_event(cfg,a["previous"],a,days,"rollback",{"eventId":a["eventId"],"evidence":summary})
            summary["rolledBack"]=True
    write(GATE/"monitor.json",summary);return summary

def adoption_status(champion,hist,current,cfg,day):
    if champion["id"]==current["id"]:return "adopted"
    if any(e["effectiveDate"]>day for e in cfg["events"]):return "pending"
    if hist.get("checks") and any(v is None for v in hist["checks"].values()):return "comparison_pending"
    if not hist["passed"]:return "not_qualified"
    if champion["spec"].get("family")=="expanded":return "implementation_pending"
    # A rolled-back or previously adopted theory is not automatically recycled.
    if any(e["event"]=="promote" and e["id"]==champion["id"] for e in cfg["events"]):
        return "previously_adopted"
    return "qualified"

def tick(days):
    cfg=config();monitor(cfg,days);cfg=config()
    current=active_for(today(),cfg)
    latest=load(STORE/"latest.json")
    if not latest:return
    from build_lab_dashboard import ranked_for_research,research_score
    champion=(ranked_for_research(latest) or [latest["champion"]])[0]
    champion={**champion,"score":research_score(champion)}
    hist=historical_gate(champion,latest,current)
    # Preserve old trials and evidence as archives, but close the active pointer.
    pointer=load(GATE/"trial.json")
    if pointer:
        path=GATE/"trials"/pointer["trialId"]/"trial.json"
        trial=load(path)
        if trial and trial.get("status")=="running":
            trial.update(status="superseded",supersededReason="prospective_validation_retired")
            write(path,trial)
        (GATE/"trial.json").unlink(missing_ok=True)
    status=adoption_status(champion,hist,current,cfg,today())
    effective=None
    if status=="qualified":
        event=new_event(cfg,{**champion,"codeDigest":digest()},current,days,"promote",
                        {"mode":"historical-only","round":lab().report_number(latest),
                         "sourceCommit":latest["sourceCommit"],"historical":hist})
        effective=event["effectiveDate"];status="promoted"
    elif status=="pending":
        event=next(e for e in reversed(cfg["events"]) if e["effectiveDate"]>today())
        if event["event"]=="promote" and event["id"]==champion["id"]:
            effective=event["effectiveDate"];status="promoted"
    summary={"mode":"historical-only","id":champion["id"],
          "round":lab().report_number(latest),"sourceCommit":latest["sourceCommit"],
          "status":status,"historical":hist,"effectiveDate":effective,
          "historicalScore":champion.get("score"),
          "historicalResults":{period:{"candidate":champion[period],"baseline":latest["baseline"][period]}
                               for period in ("development","check")},
          "productionPromoted":status in ("promoted","adopted")}
    write(GATE/"summary.json",summary)
    write(GATE/"decisions"/f"{lab().report_number(latest)}.json",summary)
