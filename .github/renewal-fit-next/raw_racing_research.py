#!/usr/bin/env python3
"""Separate experimental baseline using earlier raw results, not existing indices.
No promotion, no changes to public predictions, no current-race result fields.
"""
from __future__ import annotations
import math,re
from collections import defaultdict
from datetime import date
from functools import lru_cache
import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
import raw_racing_data as raw
import logic_lab as old
import index_research as ix
from core.policy import BASE_RESEARCH_YEARS, METRICS, research_year, validation_year

def num(v):
    try:
        f=float(v);return f if math.isfinite(f) else math.nan
    except (TypeError,ValueError):return math.nan
def clock(v):
    try:
        return 60*float(v.split(":")[0])+float(v.split(":")[1]) if ":" in v else num(v)
    except (ValueError,AttributeError):return math.nan
# Historical row inputs are immutable values, independent of target date.
# Cache only parsed prior facts, never a target outcome or fitted model.
@lru_cache(maxsize=32768)
def historical_vector(finish,time,distance,last_3f,weight,popularity,odds,passing,surface,condition):
    sec=clock(time);dist=num(distance)
    pass_order=[int(x) for x in re.findall(r"\d+",passing)]
    return (num(finish),sec,dist,dist/sec if sec>0 else math.nan,
            num(last_3f),num(weight),num(popularity),num(odds),
            pass_order[0] if pass_order else math.nan,pass_order[-1] if pass_order else math.nan,
            float("芝" in surface),float("ダ" in surface),float("障" in surface),float(condition=="良"))

@lru_cache(maxsize=4096)
def calendar_date(value):
    return date.fromisoformat(value)

def features(day,race,h,history):
    cond=(race.get("modelMeta") or {}).get("indexDetail",{}).get("raceConditions",{})
    surface=str(cond.get("surface") or "")
    distance=num(cond.get("distanceM"))
    no=int(h["no"])
    rows=history.get(raw.name(h.get("name")),[])
    # Name matching uses only known prior results. Ambiguous IDs are not guessed.
    rows=rows[-5:] if len({r["horse_id"] for r in rows if r.get("horse_id")})<=1 else []
    out=[distance,float("芝" in surface),float("ダ" in surface),float("障" in surface),
         num((race.get("horseFrames") or {}).get(str(no))),num(race.get("horseCount")),len(rows)]
    for r in reversed(rows):
        assert r["date"]<day
        out.extend(historical_vector(r.get("finish_position"),r.get("time",""),r.get("distance_m"),
                    r.get("last_3f"),r.get("weight_carried"),r.get("popularity"),r.get("win_odds"),
                    r.get("passing_order",""),r.get("surface",""),r.get("track_condition","")))
        out.append((calendar_date(day)-calendar_date(r["date"])).days)
    out.extend([math.nan]*(15*(5-len(rows))))
    return out
# A round trains one new model configuration, plus the incumbent configuration
# when the facts snapshot changes. Each model scores many policies in one pass.
# Validation-year metrics are never used to select a policy or model.
import random
DEV=tuple(map(str,BASE_RESEARCH_YEARS))
def configuration(round_no):
    rng=random.Random(9281+round_no)
    return {"window":rng.choice((22000,40000,60000,90000)),
            "refit":rng.choice((8,12,16)),
            "leaves":rng.choice((8,12,18,24)),
            "iterations":rng.choice((55,75,100)),
            "regularization":rng.choice((7,12,20)),
            "featureMode":rng.choice(("all","form","speed")),
            "source":("recalculated","full","raw","hybrid","existing","index-blend")[round_no%6],
            "index":ix.settings(rng),
            "minWinRatio":rng.choice((.3,.45,.6,.8))}
def policy_grid():
    return [{"edge":e,"place":p,"delta":d} for e in (0.,.2,.45,.7)
            for p in (0.,.35) for d in (-1,0,1)]
def feature_subset(x,mode):
    if mode=="all":return x
    # Drop previous odds/popularity for form-only models; speed-only additionally
    # drops past finish position and focuses on clock, section and course data.
    excluded={6,7} if mode=="form" else {0,6,7,8,9}
    return x[:7]+[v for i,v in enumerate(x[7:]) if i%15 not in excluded]
def market_proxy(xx):
    # Past race odds/popularity only; never the current race's final odds.
    values=[]
    for x in xx:
        odds=[x[i] for i in range(14,len(x),15) if math.isfinite(x[i]) and x[i]>0]
        values.append(max(.005,float(np.mean([1/o for o in odds])) if odds else .06))
    v=np.asarray(values);return v/v.sum()
def select(hs,pw,pp,market,pred,policy):
    best=max(pw);eligible=[i for i in range(len(hs)) if pw[i]>=best*policy.get("minWinRatio",.45)]
    structure=policy.get("structure")
    if structure=="race-switch":
        crowded=len(hs)>=14 or best/max(float(np.sum(pw)),1e-8)<.22
        policy={**policy,"edge":policy["edge"]*(1.4 if crowded else .6),"place":policy["place"]*(1.3 if crowded else .7)}
    def merit(i):
        if structure=="additive":return float(pw[i])/max(float(best),1e-8)+policy["edge"]*float(pw[i])/max(.005,market[i])
        return pw[i]/max(.005,market[i])**policy["edge"]
    main=max(eligible,key=lambda i:(merit(i),pw[i],-int(hs[i]["no"])))
    others=sorted((i for i in range(len(hs)) if i!=main),
                  key=lambda i:(-pp[i]/max(.005,market[i])**policy["place"],-pw[i],int(hs[i]["no"])))
    n=min(len(hs),max(3,2+len(pred["opponents"])+policy["delta"]))
    if structure=="portfolio":
        from theory_lab import portfolio_pair
        rows=[{"horse_number":int(h["no"]),"d3_win_prob":float(pw[i]),"d3_top3_prob":float(pp[i]),"d3_market_prob":float(market[i])} for i,h in enumerate(hs)]
        main,b,opp=portfolio_pair(rows,list(range(len(hs))),n,eligible,{i:merit(i) for i in eligible},joint_power=1.,market_power=policy["place"],mix=policy.get("portfolioMix",.65))
        chosen=[int(hs[i]["no"]) for i in [main,b,*opp]]
    else:chosen=[int(hs[i]["no"]) for i in [main]+others[:n-1]]
    return {"axes":chosen[:2],"opponents":chosen[2:],"excluded":[]}
def aggregate(years,records,key):
    t=old.bucket()
    for year in years:
        for k,v in records[year][key].items():t[k]+=v
    return {**t,**old.ratios(t)}
def score(candidate,base,yearly):
    return (candidate["winROI"]+candidate["triROI"])/2
MIN_TRAIN_ROWS=2500

def eligible_races(days):
    for day,races in days.items():
        for race in races:
            if old.excluded(race) or not race.get("prediction"):continue
            hs=(race.get("modelMeta") or {}).get("indexDetail",{}).get("horses",[])
            if len(hs)>=3:yield day,race,hs

# Separate one-hot classes, including obstacle grades and explicit unknown.
# Keep the original feature layout (especially market_proxy) unchanged.
RACE_CLASSES=("新","未","1勝","2勝","3勝","OP","L","GI","GII","GIII","JGI","JGII","JGIII",None)
def race_class_vector(value):
    value=value if value in RACE_CLASSES else None
    return [float(value==c) for c in RACE_CLASSES]

def race_class_lookup(read_day,day,race):
    from race_grade_backfill import known
    lookup=getattr(read_day,"race_grade",None)
    return lookup(day,race) if lookup else known(race)

def class_features(mode,current,horse,history):
    x=race_class_vector(current)
    if mode=="transition":
        rows=history.get(raw.name(horse.get("name")),[])
        if len({r["horse_id"] for r in rows if r.get("horse_id")})>1:rows=[]
        x+=race_class_vector(rows[-1].get("_researchClass") if rows else None)
    return x

def score_index_race(config,day,race,hs,history,context,model,grade_lookup=None):
    source=config.get("source","raw")
    raw_x=[features(day,race,h,history) for h in hs]
    # Avoid constructing unused feature branches. Keep the raw vectors for
    # market estimation and history coverage in every source mode.
    xx=[feature_subset(x,config["featureMode"]) for x in raw_x] if source not in ("existing","recalculated","index-blend") else None
    if source!="raw":
        recalc=ix.recalculate(day,race,hs,history,config["index"],raw.name) if context and source!="existing" else None
        existing=[ix.existing(h) for h in hs] if source in ("existing","index-blend","full") else None
        if source=="existing":xx=[x[:7]+e for x,e in zip(raw_x,existing)]
        elif source=="recalculated":xx=[x[:7]+z for x,z in zip(raw_x,recalc)]
        elif source=="hybrid":xx=[x+z for x,z in zip(xx,recalc)]
        elif source=="index-blend":xx=[x[:7]+e+z for x,e,z in zip(raw_x,existing,recalc)]
        elif source=="full":xx=[x+e+z for x,e,z in zip(xx,existing,recalc)]
    mode=config.get("raceClassMode")
    if mode:
        current=grade_lookup(day,race) if grade_lookup else race_class_lookup(None,day,race)
        xx=[x+class_features(mode,current,h,history) for x,h in zip(xx,hs)]
    probabilities=None
    if model:
        w,p=model;x=np.asarray(xx)
        pw=canonical_index_probabilities(w,x)
        pp=canonical_index_probabilities(p,x)
        market=market_proxy(raw_x)
        probabilities=[pw.tolist(),pp.tolist(),market.tolist()]
    return {"date":day,"id":race["raceId"],"horses":[int(h["no"]) for h in hs],
            "rawHistoryRunners":sum(x[6]>0 for x in raw_x),"probabilities":probabilities},xx


def canonical_index_probabilities(estimator,x):
    """Use a deterministic tree reduction and stable probability precision.

    Parallel ExtraTrees predict_proba accumulates trees as worker threads
    acquire a lock; that summation order can differ between independent
    workers and flip exact selection ties. Fit remains parallel. Prediction
    sums trees in their fixed estimator order. Canonicalize the numerical
    noise at the scoring boundary, before any rule sees the probabilities.
    """
    final=estimator.steps[-1][1] if hasattr(estimator,"steps") else estimator
    if hasattr(final,"estimators_") and hasattr(final,"n_jobs"):
        final.n_jobs=1
    return np.round(estimator.predict_proba(x)[:,1],12)


def index_estimators(config):
    """Bounded deterministic alternatives, fitted only on earlier completed days."""
    algorithm=config.get("algorithm","histogram")
    kw=dict(max_iter=config["iterations"],max_leaf_nodes=config["leaves"],min_samples_leaf=70,l2_regularization=config["regularization"])
    if algorithm=="histogram":
        return tuple(HistGradientBoostingClassifier(**kw,random_state=seed) for seed in (21,22))
    if algorithm=="logistic":
        from sklearn.pipeline import make_pipeline
        from sklearn.impute import SimpleImputer
        from sklearn.preprocessing import StandardScaler
        from sklearn.linear_model import LogisticRegression
        return tuple(make_pipeline(SimpleImputer(strategy="median",keep_empty_features=True),StandardScaler(),LogisticRegression(C=1/max(config["regularization"],1),max_iter=150,random_state=seed)) for seed in (21,22))
    if algorithm=="extra-trees":
        from sklearn.pipeline import make_pipeline
        from sklearn.impute import SimpleImputer
        from sklearn.ensemble import ExtraTreesClassifier
        return tuple(make_pipeline(SimpleImputer(strategy="median",keep_empty_features=True),ExtraTreesClassifier(n_estimators=min(48,config["iterations"]),max_leaf_nodes=config["leaves"]*4,min_samples_leaf=70,n_jobs=2,random_state=seed)) for seed in (21,22))
    raise ValueError("Unknown index algorithm: "+str(algorithm))


def parallel_fit_available():
    """Use two independent fits only on a runner with four usable CPUs."""
    import os
    count=getattr(os,"process_cpu_count",os.cpu_count)() or 1
    return count>=4 and all(os.environ.get(k)=="2" for k in
                            ("OMP_NUM_THREADS","OPENBLAS_NUM_THREADS","MKL_NUM_THREADS"))


def fit_index_pair(config,x,wins,places,*,parallel=None):
    # Same inputs, estimator seeds, ordering and refit dates as serial fitting.
    # Only histogram learners use this path; keep other estimators unchanged.
    w,p=index_estimators(config)
    enabled=parallel_fit_available() if parallel is None else parallel
    if enabled and config.get("algorithm","histogram")=="histogram":
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=2) as pool:
            first=pool.submit(w.fit,x,wins)
            second=pool.submit(p.fit,x,places)
            first.result()
            second.result()
    else:
        w.fit(x,wins)
        p.fit(x,places)
    return w,p


def walk_forward_index_scores(config,days,read_day,*,target_day=None,pending_days=(),capture_target=None):
    # Only earlier completed days enter the feature history and training.
    from time import perf_counter
    phase=defaultdict(float);fits=0;started=perf_counter()
    history=defaultdict(list);training=[];wins=[];places=[];last_fit=-100;model=None
    source=config.get("source","raw");context=ix.Context() if source in ("recalculated","hybrid","index-blend","full") else None
    completed_count=0
    class_mode=config.get("raceClassMode")
    grade_lookup=(lambda day,race:race_class_lookup(read_day,day,race)) if class_mode else None
    pending_days=set(pending_days)
    # Pre-2020 careers are warm-up facts, not training/evaluation outcomes.
    # Only use them when the fixed research period actually starts in 2020.
    tick=perf_counter()
    if days and min(days).startswith("2020-") and hasattr(read_day,"prior_days"):
        from race_grade_backfill import grade
        for day,records in read_day.prior_days():
            if day>=min(days):raise ValueError("prior history crosses research boundary")
            completed=[]
            for rec in records.values():
                if rec.get("conflicts"):continue
                rows=list(rec.get("rows",{}).values())
                if class_mode=="transition":
                    rows=[{**r,"_researchClass":grade(r.get("race_name"))} for r in rows]
                if context:rows=context.enrich(rows,day);completed.extend(rows)
                for r in rows:
                    if r.get("date")==day and r.get("horse_name") and r.get("horse_id") and raw.integer(r.get("finish_position")) is not None:
                        history[raw.name(r["horse_name"])].append(r)
            if context:context.update(completed)
    phase["warmup"]=perf_counter()-tick
    for day,races in days.items():
        i=completed_count
        if len(training)>=MIN_TRAIN_ROWS and i-last_fit>=config["refit"]:
            tick=perf_counter()
            x=np.asarray(training[-config["window"]:],dtype=float)
            model=fit_index_pair(config,x,wins[-len(x):],places[-len(x):]);last_fit=i
            phase["fit"]+=perf_counter()-tick;fits+=1
        if day==target_day and capture_target is not None:
            # Capture the fully trained state exactly at the target boundary.
            # The generator returns before any target outcome/raw is accessed.
            def score_target(race):
                hs=(race.get("modelMeta") or {}).get("indexDetail",{}).get("horses",[])
                if old.excluded(race) or not race.get("prediction") or len(hs)<3:
                    raise ValueError("Missing target prediction inputs")
                return hs,score_index_race(config,day,race,hs,history,context,model,grade_lookup)[0]
            capture_target(score_target)
            return
        pending=[]
        for race in races:
            if old.excluded(race) or not race.get("prediction"):continue
            hs=(race.get("modelMeta") or {}).get("indexDetail",{}).get("horses",[])
            if len(hs)<3:continue
            tick=perf_counter()
            entry,xx=score_index_race(config,day,race,hs,history,context,model,grade_lookup)
            phase["score"]+=perf_counter()-tick
            yield entry
            # An unfinalized target is scored without consulting its result,
            # nonstarter labels or same-day raw records.
            if day==target_day or day in pending_days:continue
            result=race["result"]
            winning={int(n) for n in result["places"][0]};top={int(n) for g in result["places"][:3] for n in g}
            non={int(n) for n in (race.get("modelMeta") or {}).get("nonStarters",[])}
            pending.extend((x,int(h["no"]) in winning,int(h["no"]) in top) for x,h in zip(xx,hs) if int(h["no"]) not in non)
        if day==target_day:return
        if day in pending_days:continue
        tick=perf_counter()
        completed_count+=1
        for x,w,p in pending:training.append(x);wins.append(w);places.append(p)
        completed=[]
        day_classes={str(r["raceId"]):grade_lookup(day,r) for r in races} if class_mode=="transition" else {}
        for rid,rec in read_day(day).items():
            if rec.get("conflicts"):continue
            records=list(rec.get("rows",{}).values())
            if class_mode=="transition":
                records=[{**r,"_researchClass":day_classes.get(str(rid))} for r in records]
            if context:records=context.enrich(records,day);completed.extend(records)
            for r in records:
                if r.get("date")==day and r.get("horse_name") and r.get("horse_id") and raw.integer(r.get("finish_position")) is not None:
                    history[raw.name(r["horse_name"])].append(r)
        if context:context.update(completed)
        phase["history"]+=perf_counter()-tick
        if i%50==0:print("RAW RESEARCH",day,flush=True)
    import json
    print("INDEX PHASE TIMING",json.dumps({"algorithm":config.get("algorithm","histogram"),"fits":fits,"days":completed_count,"elapsedSeconds":round(perf_counter()-started,3),"phaseSeconds":{k:round(v,3) for k,v in phase.items()}},sort_keys=True),flush=True)

def prediction_from_score(race,hs,entry,policy):
    pred=(race.get("modelMeta") or {}).get("labProduction",{}).get("originalPrediction") or race["prediction"]
    if entry["probabilities"] is None:return pred
    pw,pp,market=map(np.asarray,entry["probabilities"])
    return select(hs,pw,pp,market,pred,policy)


def evaluate_config(config,policies,days=None,read_day=None,score_cache=None,prediction_sink=None):
    from time import perf_counter
    from core.index_score_cache import cache_key,load_scores,save_scores
    days=raw.expected_days() if days is None else days
    read_day=raw.read_day if read_day is None else read_day
    if list(days)!=sorted(days):
        raise ValueError("Raw research dates must be in chronological order")
    races=list(eligible_races(days))
    expected=[(day,race["raceId"],[int(h["no"]) for h in hs]) for day,race,hs in races]
    started=perf_counter()
    identity=(score_cache.get("gradeIdentity") if config.get("raceClassMode") else score_cache["rawIdentity"]) if score_cache else None
    key=cache_key(days,config,identity,score_cache["runtime"],MIN_TRAIN_ROWS) if identity else None
    cached=load_scores(score_cache["directory"],key,expected) if key else None
    generated=[] if key and cached is None else None
    stream=iter(cached) if cached is not None else walk_forward_index_scores(config,days,read_day)
    totals={day[:4]:{"baseline":old.bucket(),**{str(k):old.bucket() for k in range(len(policies))}} for day in days}
    counts=defaultdict(lambda:{"races":0,"rawHistoryRunners":0,"runners":0,"coldStartRaces":0})
    for (day,race,hs),entry in zip(races,stream,strict=True):
        if (entry["date"],entry["id"],entry["horses"])!=(day,race["raceId"],[int(h["no"]) for h in hs]):
            raise ValueError("Index score/race order mismatch")
        if generated is not None:generated.append(entry)
        year=day[:4]
        bucket=totals[year]
        result=race["result"]
        pred=(race.get("modelMeta") or {}).get("labProduction",{}).get("originalPrediction") or race["prediction"]
        probabilities=entry["probabilities"]
        if probabilities is not None:
            old.add(bucket["baseline"],pred,result)
            pw,pp,market=map(np.asarray,probabilities)
            for k,policy in enumerate(policies):
                pick=select(hs,pw,pp,market,pred,policy)
                old.add(bucket[str(k)],pick,result)
                if prediction_sink:prediction_sink(k,day,race["raceId"],pick)
        else:
            counts[year]["coldStartRaces"]+=1
            old.add_many(pred,result,bucket["baseline"],*(bucket[str(k)] for k in range(len(policies))))
            if prediction_sink:
                for k in range(len(policies)):prediction_sink(k,day,race["raceId"],pred)
        counts[year]["races"]+=1;counts[year]["runners"]+=len(hs)
        counts[year]["rawHistoryRunners"]+=entry["rawHistoryRunners"]
    stored=save_scores(score_cache["directory"],key,generated,expected) if generated is not None else False
    print("INDEX SCORE CACHE", "hit" if cached is not None else "stored" if stored else "miss",
          "elapsed",round(perf_counter()-started,3),flush=True)
    dev=[y for y in totals if research_year(y)];check=[y for y in totals if validation_year(y)]
    base=aggregate(dev,totals,"baseline")
    candidates=[]
    for k,policy in enumerate(policies):
        key=str(k)
        annual={y:{"baseline":{**b["baseline"],**old.ratios(b["baseline"])},
                   "candidate":{**b[key],**old.ratios(b[key])}} for y,b in totals.items()}
        a=aggregate(dev,totals,key)
        candidates.append({"config":config,"policy":policy,"score":score(a,base,annual),
                           "development":a,"validation":aggregate(check,totals,key),
                           "years":{y:{**counts[y],"baseline":v["baseline"],"raw_probability":v["candidate"]} for y,v in annual.items()}})
    return candidates
def evaluate():
    coverage=raw.load(raw.STORE/"coverage.json",{})
    if not coverage:print("Raw data not collected yet");return
    prior=raw.load(raw.STORE/"research.json",{})
    round_no=int(prior.get("round",0))+1
    new=configuration(round_no);policies=[{**p,"minWinRatio":new["minWinRatio"]} for p in policy_grid()]
    records=evaluate_config(new,policies)
    previous=prior.get("champion")
    if previous:
        if prior.get("fingerprint")==coverage["fingerprint"]:
            records.append({**previous,"score":score(previous["development"],None,None)})
        elif previous["config"]==new:
            pass # grid includes every previous policy
        else:
            records+=evaluate_config(previous["config"],[previous["policy"]])
    champion=max(records,key=lambda r:r["score"])
    result={"version":3,"round":round_no,"evaluatedThisRound":len(policies)+(1 if previous and prior.get("fingerprint")!=coverage["fingerprint"] and previous["config"]!=new else 0),
            "fingerprint":coverage["fingerprint"],"updatedAt":raw.now(),"experimental":True,
            "champion":champion,"years":champion["years"],"lastSource":new["source"]}
    result["evaluatedTotal"]=prior.get("evaluatedTotal",0)+result["evaluatedThisRound"]
    raw.write(raw.STORE/"research_rounds"/f"{round_no:06d}.json",
              {**{k:v for k,v in result.items() if k not in ("years","champion")},
               "champion":{k:v for k,v in champion.items() if k!="years"},
               "candidates":[{k:v for k,v in r.items() if k!="years"} for r in records]})
    raw.write(raw.STORE/"research.json",result)
    print("RAW RESEARCH DONE",round_no,"score",champion["score"],flush=True)

if __name__=="__main__":evaluate()
