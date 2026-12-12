"""Conservative automatic promotion and rollback of fixed, tested theories.

No retrospective rewrite. Adoption uses completed research and validation
periods only. Post-adoption paired monitoring is observational.
"""
from __future__ import annotations
import hashlib,json,math
from copy import deepcopy
from datetime import datetime,timedelta,timezone
from pathlib import Path
import numpy as np
from core.schema_versions import PROMOTION_VERSION
import settlement_rules as settlement
from core.policy import METRICS, REFIT_DATES, MONITOR_DATES, MONITOR_MIN_RACES, MONITOR_MIN_DROP

ROOT=Path(__file__).resolve().parents[1]
STORE=ROOT/"data/history_cache/continuous_lab"
GATE=STORE/"promotion"
CONFIG=GATE/"production.json"
VERSION=PROMOTION_VERSION
JST=timezone(timedelta(hours=9))
LEGACY={"id":"unified-d3-main-v1","spec":None}
MIN_GAIN=MONITOR_MIN_DROP

def lab():
    import continuous_lab
    return continuous_lab
def load(p,default=None):return lab().load(p,default)
def write(p,d):lab().write(p,d)
def now():return datetime.now(timezone.utc).isoformat()
def today():return datetime.now(JST).date().isoformat()
def digest():
    h=hashlib.sha256()
    for p in ("continuous_lab.py","theory_lab.py","single_win_d3.py","single_win_d2.py","logic_lab.py","promotion_gate.py","core/policy.py","jra/baseline_v68.py"):
        h.update(p.encode());h.update((ROOT/"scripts"/p).read_bytes())
    return h.hexdigest()

def runtime_manifest():
    """Conservative provenance for new adoptions; capture all local Python inputs."""
    import sys,subprocess
    from importlib.metadata import version,PackageNotFoundError
    paths=[p for p in (ROOT/"scripts").rglob("*.py") if not p.name.startswith("test_")]
    paths.extend(p for p in ROOT.glob("*.py") if not p.name.startswith("test_"))
    paths.append(ROOT/"requirements.txt")
    files={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(paths)}
    packages={}
    for name in ("numpy","scipy","scikit-learn","pandas","joblib","threadpoolctl"):
        try:packages[name]=version(name)
        except PackageNotFoundError:packages[name]=None
    from core.research_runtime import identity
    return {"version":2,"commit":subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip(),
            "files":files,"python":sys.version.split()[0],"packages":packages,
            "runtime":identity(ROOT)}

def verify_runtime_manifest(manifest):
    if not manifest:return
    # A changed file cannot silently replace the adopted implementation.
    for rel,expected in manifest["files"].items():
        path=ROOT/rel
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=expected:
            raise RuntimeError("Adopted dependency changed: "+rel)
    if manifest.get("version",1)>=2:
        from core.research_runtime import identity
        actual=identity(ROOT)
        expected=manifest.get("runtime")
        if not expected:raise RuntimeError("Adopted runtime identity missing")
        # Numerical dependency versions and Python ABI must agree. pandas is
        # optional in the live updater and is not a model input; thread limits
        # are applied explicitly to promoted inference below.
        for key in ("code","python","platform"):
            if actual.get(key)!=expected.get(key):raise RuntimeError("Adopted runtime changed: "+key)
        for name in ("numpy","scipy","scikit-learn","joblib","threadpoolctl"):
            if actual["packages"].get(name)!=expected["packages"].get(name):
                raise RuntimeError("Adopted numerical dependency changed: "+name)

def config():
    d=load(CONFIG,{"version":VERSION,"events":[]})
    if d.get("version")!=VERSION:raise ValueError("Invalid production gate version")
    return d

def active_for(day,cfg=None):
    c=cfg if cfg is not None else config()
    return next((e for e in reversed(c["events"]) if e["effectiveDate"]<=day),
                {"id":LEGACY["id"],"spec":None,"previous":None,"event":"initial"})

def comparison_incumbent(cfg):
    """Compare against the last registered adoption even before activation.

    This is deliberately separate from active_for(), which remains the
    effective-date contract for actual predictions and monitoring.
    """
    return cfg["events"][-1] if cfg["events"] else {**LEGACY,"previous":None,"event":"initial"}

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
    def period(rows,period_years):
        return total_score({"yearly":{y:rows.get(y) for y in period_years}})
    check_score=period(cand["yearly"],check_years)
    incumbent_check=period(reference,check_years)
    research_years=sorted(str(y) for y in report.get("developmentYears",[]))
    research_score=period(cand["yearly"],research_years)
    incumbent_research=period(reference,research_years)
    checks={"researchImprovement":research_score>incumbent_research if research_score is not None and incumbent_research is not None else None,
            "checkImprovement":check_score>incumbent_check if check_score is not None and incumbent_check is not None else None}
    return {"passed":all(v is True for v in checks.values()),"checks":checks,
            "overallScore":overall,"incumbentScore":incumbent_score,"incumbentId":current["id"],
            "researchScore":research_score,"incumbentResearchScore":incumbent_research,
            "checkScore":check_score,"incumbentCheckScore":incumbent_check,
            "yearCount":len(years),"researchYearCount":len(research_years),
            "policy":"period-score-v7"}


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
    mod=lab().Model(families);training=[];count=0;last=-REFIT_DATES;fit_rows=None
    prior=[d for d in lab().live_complete(days) if d["date"]<day and d["date"][:4]==day[:4]]
    for i,d in enumerate(prior):
        if count>=lab().MIN_TRAIN and i-last>=REFIT_DATES:fit_rows=list(training);last=i
        for r in d["races"]:
            if lab().excluded(r):continue
            training.extend(lab().features(d["date"],r,True));count+=1
    if count>=lab().MIN_TRAIN and len(prior)-last>=REFIT_DATES:fit_rows=training
    if fit_rows:
        from threadpoolctl import threadpool_limits
        with threadpool_limits(limits=2):mod.fit(fit_rows)
    return mod

def predict(model,day,r,spec):
    rows=lab().features(day,r)
    n,danger=lab().original_pool(r)
    from threadpoolctl import threadpool_limits
    with threadpool_limits(limits=2):
        p=lab().choose(model.score(rows)[spec["family"]],danger,n,spec)
    allowed={int(x["horse_number"]) for x in rows}
    assert set(p["axes"]+p["opponents"])<=allowed
    settlement.main_horse(p)
    return p

def index_live_history(data,day,event):
    """Build the live index context using its adoption research period."""
    from core.policy import LIVE_HISTORY_START
    origin=next((e for e in reversed(config()["events"]) if e["event"]=="promote" and e["id"]==event["id"]),None)
    if origin is None:raise RuntimeError("Missing index adoption origin")
    number=origin.get("reason",{}).get("round")
    if not isinstance(number,int):raise RuntimeError("Missing index research round")
    report=load(STORE/"rounds"/str(number)/"report.json")
    if not report or not report.get("rawCommit"):raise RuntimeError("Missing index research report")
    candidate=next((c for c in report["ranked"] if c["id"]==event["id"]),None)
    if not candidate or candidate["spec"]!=event["spec"]:raise RuntimeError("Index specification mismatch")
    years=sorted(map(int,candidate["yearly"]))
    commit=lab().head()
    historical={}
    for year in years:
        if year>=LIVE_HISTORY_START or year>int(day[:4]):continue
        for entry in lab().read_year(commit,year):
            if entry["date"]<day:historical[entry["date"]]=entry["races"]
    for entry in lab().live_complete(data["days"]):
        if entry["date"]<day:historical[entry["date"]]=entry["races"]
    return dict(sorted(historical.items())),commit


def index_live_scorer(data,day,event):
    from core.frozen_raw_days import reader
    from index_shadow import prepare_live_scorer
    historical,commit=index_live_history(data,day,event)
    return prepare_live_scorer(event["spec"],historical,day,reader(ROOT,commit))


def live_context(data,day,target_races=None):
    a=active_for(day)
    if not a.get("spec"):return None
    from core.adopted_runtime import current
    prev=a.get("previous") or LEGACY
    active=[e for e in (a,prev) if e.get("spec")]
    matching=[e for e in active if current(e)]
    families={e["spec"]["family"] for e in matching if e["spec"]["family"]!="expanded"}
    model=fitted_model(data["days"],day,families) if families else None
    scorers={e["id"]:index_live_scorer(data,day,e) for e in matching if e["spec"]["family"]=="expanded"}
    for e in active:
        if e in matching:continue
        if target_races is None or not e.get("runtimeManifest"):
            raise RuntimeError("Frozen live prediction requires complete target batch and runtime")
        from core.frozen_inference import predict as frozen_predict
        raw_commit=None
        if e["spec"]["family"]=="expanded":
            historical,raw_commit=index_live_history(data,day,e)
            prior=[{"date":d,"races":r} for d,r in historical.items()]
        else:prior=[d for d in lab().live_complete(data["days"]) if d["date"]<day]
        picks=frozen_predict(ROOT,e,day,prior,target_races,raw_commit=raw_commit)
        scorers[e["id"]]=lambda race,picks=picks:deepcopy(picks[race["raceId"]])
    return (a,prev,{"index":scorers,"selection":model})

def apply_live(r,day,context):
    if not context:return
    if r.get("result") or (r.get("modelMeta") or {}).get("labProduction"):return
    a,prev,model=context;meta=r["modelMeta"]
    # Called after legacy unified selection; keep its original picks for audit.
    original=deepcopy(r["prediction"]);danger=list(r.get("danger") or [])
    def choose(event):
        if not event.get("spec"):return original
        if isinstance(model,dict):
            if event["id"] in model["index"]:return model["index"][event["id"]](r)
            return predict(model["selection"],day,r,event["spec"])
        return predict(model,day,r,event["spec"])
    previous=choose(prev)
    p=choose(a)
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

def new_event(cfg,chosen,previous,days,event,reason,*,preflight=None):
    # Retried decisions must not append a second event for the same transition.
    existing=next((e for e in cfg["events"] if e["event"]==event and
                   ((event=="promote" and e["id"]==chosen["id"]) or
                    (event=="rollback" and e.get("reason",{}).get("eventId")==reason.get("eventId")))),None)
    if existing:return existing
    e={"id":chosen["id"],"spec":deepcopy(chosen.get("spec")),"codeDigest":chosen.get("codeDigest"),
       "eventId":lab().sha([event,chosen["id"],now()])[:16],
       "effectiveDate":effective_date(days),"createdAt":now(),"event":event,"reason":deepcopy(reason),
       "previous":{"id":previous["id"],"spec":deepcopy(previous.get("spec")),"codeDigest":previous.get("codeDigest")}}
    if chosen.get("runtimeManifest"):e["runtimeManifest"]=deepcopy(chosen["runtimeManifest"])
    if previous.get("runtimeManifest"):e["previous"]["runtimeManifest"]=deepcopy(previous["runtimeManifest"])
    if preflight:preflight(e)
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
    blocks=len(rows)//MONITOR_DATES
    if not blocks:return {"dates":len(rows),"races":sum(x["baseline"]["n"] for x in rows),"monitorOnly":True}
    # Evaluate completed blocks cumulatively; use stringent bound and only new block.
    rows=rows[:blocks*MONITOR_DATES];summary=paired(rows,seed=blocks+79,alpha=.005/(blocks*(blocks+1)))
    summary["blocks"]=blocks
    already=load(GATE/"monitor.json",{})
    if already.get("eventId")==a["eventId"] and already.get("blocks",0)>=blocks and already.get("monitorOnly") is True:return already
    summary["eventId"]=a["eventId"]
    # Retrospective degradation is evidence for review, not a promotion or
    # rollback instruction. Subsequent candidates use the ordinary two gates.
    summary["monitorOnly"]=True
    summary["degradationDetected"]=summary["races"]>=MONITOR_MIN_RACES and any(
        v["delta"]<=-MIN_GAIN and v["upper"]<0 for v in summary["intervals"].values())
    write(GATE/"monitor.json",summary);return summary

def adoption_status(champion,hist,current,cfg,day):
    # Preserve already registered adoption status (including future activation).
    scheduled=[e for e in cfg["events"] if e["effectiveDate"]>day]
    if champion["id"]==current["id"]:
        return "pending" if scheduled and scheduled[-1]["id"]==champion["id"] else "adopted"
    if scheduled and scheduled[-1]["event"]=="promote" and scheduled[-1]["id"]==champion["id"]:
        return "pending"
    checks=hist.get("checks") or {}
    # One proven failed condition is decisive even if another is unavailable.
    if any(v is False for v in checks.values()):return "not_qualified"
    if any(v is None for v in checks.values()):return "comparison_pending"
    if not hist["passed"]:return "not_qualified"
    if scheduled:return "pending"
    if champion["spec"].get("family")=="expanded":
        evidence=champion.get("predictionFingerprints",{})
        years=champion.get("yearly",{})
        if not years or set(evidence)!=set(years) or any(not isinstance(v,dict) or not __import__("re").fullmatch(r"[a-f0-9]{64}",str(v.get("sha256"))) or v.get("races")!=years[y].get("n") for y,v in evidence.items()):
            return "implementation_pending"
    # A rolled-back or previously adopted theory is not automatically recycled.
    if any(e["event"]=="promote" and e["id"]==champion["id"] for e in cfg["events"]):
        return "previously_adopted"
    return "qualified"

def record_forward_observations(days):
    """Private observational ledger; never consulted by the promotion gate.

    Only canonical predictions first observed before their racing date qualify.
    No historical reconstruction or same-day backfill is recorded as prospective.
    """
    path=GATE/"forward_observations.json"
    ledger=load(path,{"version":1,"races":{}})
    records=ledger["races"];changed=False;day_now=today()
    for day in days:
        for race in day.get("races",[]):
            rid=race["raceId"]
            if rid in records:
                item=records[rid]
                if race.get("result") and race.get("status") in ("hit","miss"):
                    outcome=lab().old.bucket()
                    lab().old.add(outcome,item["prediction"],race["result"])
                    if item.get("settlement")!=outcome:
                        item["settlement"]=outcome;changed=True
                continue
            if day["date"]<=day_now or race.get("result") or lab().excluded(race) or not race.get("prediction"):continue
            meta=race.get("modelMeta") or {}
            if meta.get("labReplay") or race.get("historicalReconstruction"):continue
            production=meta.get("labProduction") or {}
            records[rid]={"date":day["date"],"observedAt":now(),"theoryId":production.get("id",LEGACY["id"]),
                          "eventId":production.get("eventId","initial"),"prediction":deepcopy(race["prediction"])}
            changed=True
    if changed:write(path,ledger)

def tick(days):
    cfg=config();monitor(cfg,days)
    record_forward_observations(days)
    current=comparison_incumbent(cfg)
    latest=load(STORE/"latest.json")
    if not latest:return
    from build_lab_dashboard import ranked_for_research,research_score
    champion=(ranked_for_research(latest) or [latest["champion"]])[0]
    champion={**champion,"score":research_score(champion)}
    hist=historical_gate(champion,latest,current)
    # Re-running the originating adoption round must not replace its original
    # successful comparison with a meaningless comparison against itself.
    registered=next((e for e in reversed(cfg["events"])
                     if e["event"]=="promote" and e["id"]==champion["id"]
                     and e.get("reason",{}).get("round")==lab().report_number(latest)),None)
    if registered and registered.get("reason",{}).get("historical"):
        hist=registered["reason"]["historical"]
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
    # An already-started older-period round may finish, but cannot promote
    # against the obsolete period after an extension has been activated.
    from research_period import ready_years
    if status=="qualified" and not set(ready_years()).issubset(latest.get("developmentYears",[])):
        status="comparison_pending"
    effective=None
    if registered:
        effective=registered["effectiveDate"];status="promoted"
    elif status=="qualified":
        runtime=runtime_manifest()
        research_runtime=latest.get("researchManifest",{}).get("runtime")
        if research_runtime:
            from core.research_runtime import verify
            verify(research_runtime,runtime["runtime"])
        def preflight(proposed):
            # No adoption is registered until exact research evidence and
            # complete public reconstruction both succeed in isolation.
            from tempfile import TemporaryDirectory
            from unittest.mock import patch
            import production_replay as projection
            with TemporaryDirectory(prefix="predictjra-adoption-") as temp:
                cache=Path(temp)/"cache"
                with patch.multiple(projection,CACHE=cache,MANIFEST=cache/"manifest.json"):
                    ready=projection.prepare([*cfg["events"],proposed],activate=False)
                    if not ready or not ready.get("researchVerification"):
                        raise RuntimeError("Adoption preflight incomplete")
        event=new_event(cfg,{**champion,"codeDigest":digest(),"runtimeManifest":runtime},current,days,"promote",
                        {"mode":"historical-only","round":lab().report_number(latest),
                         "sourceCommit":latest["sourceCommit"],"historical":hist},
                        preflight=preflight if champion["spec"].get("family")=="expanded" else None)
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
