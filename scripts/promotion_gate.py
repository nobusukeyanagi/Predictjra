"""Conservative automatic promotion and rollback of fixed, tested theories.

No retrospective rewrite. Prospective snapshots are immutable, date-strict
and paired against the actually published picks. No AI API or arbitrary code.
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
MILESTONES=((30,1000),(60,2000),(90,3000))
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

def historical_gate(candidate,report):
    b=report["baseline"]
    checks={}
    for period in ("development","check"):
        a=candidate[period];base=b[period]
        checks[period+"Both"]=all(a[m]>=base[m] for m in METRICS)
        checks[period+"Gain"]=max(a[m]-base[m] for m in METRICS[:2])>=MIN_GAIN
    rp=STORE/"epochs"/str(report["epoch"])/str(report["round"])
    annual=True;worst=0.
    for y,v in candidate["yearly"].items():
        d=load(rp/f"{y}.json",{})
        t=d.get("totals",{}).get("baseline")
        if not t:annual=False;continue
        b0=lab().old.ratios(t)
        worst=min(worst,*[v[m]-b0[m] for m in METRICS[:2]])
    checks["annualStability"]=annual and worst>=-MAX_ANNUAL_DROP
    return {"passed":all(checks.values()),"checks":checks,"worstAnnualDelta":worst}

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

def prospective_gate(summary):
    if not summary.get("baseline"):return False
    a,b=summary["candidate"],summary["baseline"];i=summary["intervals"]
    return (summary["dates"]>=30 and summary["races"]>=1000
            and all(a[m]>=b[m] for m in METRICS)
            and max(a[m]-b[m] for m in METRICS[:2])>=MIN_GAIN
            and all(i[m]["lower"]>=0 for m in METRICS[:2]))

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

def settle_trial(path,trial,days):
    lookup={d["date"]:d for d in days}
    rows=[]
    for file in sorted((path/"days").glob("*.json")):
        snap=load(file)
        if snap["trialId"]!=trial["trialId"]:raise ValueError("Trial ID mismatch")
        if not snap.get("settled"):
            d=lookup.get(snap["date"])
            if not d or not lab().complete_day(d):continue
            by={r["raceId"]:r for r in d["races"]}
            a=lab().old.bucket();b=lab().old.bucket();missing=[]
            for rid,item in snap["picks"].items():
                if rid not in by:
                    missing.append(rid);continue
                r=by[rid]
                lab().legacy.validate_result_payload(r["result"],rid)
                # Do not silently compare against a changed production prediction.
                if r["prediction"]!=item["baseline"]:
                    snap["invalidReason"]="Published baseline changed";break
                lab().old.add(a,item["baseline"],r["result"]);lab().old.add(b,item["candidate"],r["result"])
            if snap.get("invalidReason"):write(file,snap);continue
            if missing:
                # Cancellation must not make an incomplete day count as evidence.
                snap["invalidReason"]="Canceled or missing race IDs";snap["missing"]=missing;write(file,snap);continue
            snap.update(settled=True,baseline=a,candidate=b,settledAt=now());write(file,snap)
        if snap.get("settled") and snap["baseline"]["n"]:rows.append(snap)
    return rows

def freeze_trial(path,trial,days):
    day_now=today()
    for d in days:
        day=d["date"];file=path/"days"/(day+".json")
        if day<=day_now or file.exists() or not d.get("races") or any(r.get("result") for r in d["races"]):continue
        if active_for(day)["id"]!=trial["baselineId"]:continue
        model=fitted_model(days,day,[trial["spec"]["family"]]);picks={}
        for r in d["races"]:
            if lab().excluded(r):continue
            picks[r["raceId"]]={"baseline":deepcopy(r["prediction"]),"candidate":predict(model,day,r,trial["spec"])}
        if picks:write(file,{"version":VERSION,"trialId":trial["trialId"],"date":day,"recordedAt":now(),"picks":picks,"settled":False})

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

def tick(days):
    cfg=config();mon=monitor(cfg,days);cfg=config()
    current=active_for(today(),cfg)
    pending=any(e["effectiveDate"]>today() for e in cfg["events"])
    latest=load(STORE/"latest.json")
    pointer=load(GATE/"trial.json")
    if not latest:return
    champion=latest["champion"];hist=historical_gate(champion,latest)
    # Never select a challenger using check-year rankings. Check only the frozen
    # development champion against the gate; no mining for passing check scores.
    if pointer:
        path=GATE/"trials"/pointer["trialId"];trial=load(path/"trial.json")
        if not trial:raise ValueError("Missing durable trial")
        rows=settle_trial(path,trial,days)
        if trial.get("status")=="running" and (trial["codeDigest"]!=digest() or trial["baselineId"]!=current["id"]):
            trial["status"]="superseded"
        if trial.get("status")=="running":
            # Rotate an exploratory, nonqualifying trial when a qualified champion arrives.
            if not trial["historical"]["passed"] and hist["passed"] and champion["id"]!=trial["id"]:
                trial["status"]="superseded"
            elif not pending:
                freeze_trial(path,trial,days)
                looks=trial.setdefault("looks",[])
                for j,(n,r) in enumerate(MILESTONES):
                    if j<len(looks):continue
                    if len(rows)<n or sum(x["baseline"]["n"] for x in rows)<r:break
                    # First prefix satisfying both conditions; no post-hoc choice.
                    k=next(i for i in range(n,len(rows)+1) if sum(x["baseline"]["n"] for x in rows[:i])>=r)
                    # Alpha spending over trial sequence and three predeclared looks.
                    alpha=.05/(max(1,trial["number"])*(trial["number"]+1)*len(MILESTONES)*2)
                    evidence=paired(rows[:k],seed=trial["number"]*97+j,alpha=alpha)
                    looks.append(evidence)
                    if trial["historical"]["passed"] and prospective_gate(evidence):
                        chosen={**trial,"codeDigest":trial["codeDigest"]}
                        new_event(cfg,chosen,current,days,"promote",{"trialId":trial["trialId"],"evidence":evidence})
                        trial["status"]="promoted";pending=True;break
                    if j==len(MILESTONES)-1:trial["status"]="not_qualified"
        write(path/"trial.json",trial)
        summary=paired(rows) if rows else {"dates":0,"races":0,"baseline":None,"candidate":None,"intervals":{}}
        summary.update(trialId=trial["trialId"],id=trial["id"],status=trial["status"],historical=trial["historical"],
                       looks=len(trial.get("looks",[])),productionPromoted=trial["status"]=="promoted")
        write(GATE/"summary.json",summary)
        if trial["status"]=="running" or pending:return
    if pending or champion["id"]==current["id"]:return
    # Avoid retrying the same hypothesis forever on the same production baseline.
    previous=[load(p) for p in (GATE/"trials").glob("*/trial.json")]
    if any(t and t["id"]==champion["id"] and t["baselineId"]==current["id"] and t["codeDigest"]==digest() and (t["historical"]["passed"] or not hist["passed"]) for t in previous):return
    number=len(previous)+1;trial_id=lab().sha([champion["id"],current["id"],digest(),number])[:20]
    trial={"version":VERSION,"id":champion["id"],"trialId":trial_id,"number":number,"spec":champion["spec"],
           "historical":hist,"sourceCommit":latest["sourceCommit"],"epoch":latest["epoch"],"round":latest["round"],
           "baselineId":current["id"],"codeDigest":digest(),"startedAt":now(),"status":"running","looks":[]}
    path=GATE/"trials"/trial_id
    write(path/"trial.json",trial);write(GATE/"trial.json",{"trialId":trial_id})
    freeze_trial(path,trial,days)
    write(GATE/"summary.json",{"trialId":trial_id,"id":trial["id"],"status":"running","historical":hist,
                              "dates":0,"races":0,"looks":0,"baseline":None,"candidate":None,"intervals":{},"productionPromoted":False})
