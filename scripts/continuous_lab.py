#!/usr/bin/env python3
"""Bounded ongoing research, durable checkpoints, and immutable prospective trials.

Research never changes public race picks. All target-date predictions are made
without result/nonstarter labels. Development rankings never use check years.
"""
from __future__ import annotations
import argparse, hashlib, json, math, subprocess
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from itertools import product
from pathlib import Path
import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
import logic_lab as old
import theory_lab as theory
import unified_main as unified
import settlement_rules as settlement
from single_win_d2 import race_feature_rows
from single_win_d3 import D3Model, D3Policy, choose_main, legacy_fallback_scores
import update_races as legacy

ROOT=old.ROOT
STORE=ROOT/"data/history_cache/continuous_lab"
STATE=STORE/"state.json"
VERSION="continuous-v1"
LEGACY_ROUNDS=8
GRID_COUNT=8
MIN_TRAIN=180
JST=timezone(timedelta(hours=9))
DEV=(2022,2023,2024)
OLD_COUNTS={2022:3456,2023:3456,2024:3454,2025:3455}
METRICS=("winROI","triROI","winCappedROI","triCappedROI")

def load(p,default=None):
    return old.load(p) if p.exists() else default

def write(p,x): old.write(p,x)

def sha(x):
    return hashlib.sha256(json.dumps(x,sort_keys=True,separators=(",",":")).encode()).hexdigest()

def head():
    return subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip()

def live_data():
    return load(ROOT/"data/races.json")["days"]

def excluded(r): return old.excluded(r)

def complete_day(d):
    return bool(d.get("races")) and all(r.get("result") and r.get("status") in ("hit","miss","result-only") for r in d["races"])

def live_complete(days):
    return sorted([d for d in days if d["date"]>="2026-01-01" and complete_day(d)],key=lambda d:d["date"])

def fingerprint(days):
    return sha([(d["date"],[(r["raceId"],r["result"]) for r in d["races"]]) for d in live_complete(days)])

def read_year(commit,year):
    if year>=2026:
        days=[d for d in live_complete(old.source(commit,"data/races.json")["days"]) if int(d["date"][:4])==year]
    else:
        e=next(e for e in old.source(commit,"data/history_years/index.json")["years"] if int(e["year"])==year)
        days=[d for n in e["files"] for d in old.source(commit,"data/history_years/"+n)["days"]]
    ids=[r["raceId"] for d in days for r in d["races"]]
    assert len(ids)==len(set(ids)) and len(days)==len({d["date"] for d in days})
    if year<2026: assert len(ids)==OLD_COUNTS[year]
    if year==2026: assert len(ids)>=3270
    assert all(complete_day(d) for d in days)
    return sorted(days,key=lambda d:d["date"])

def report_number(record):
    if "epoch" in record:
        return (int(record["epoch"])-1)*LEGACY_ROUNDS+int(record["round"])+1
    return int(record["round"])

def round_dir(record):
    if record.get("legacyPath"):
        return STORE/record["legacyPath"]
    if "epoch" in record:
        return STORE/"epochs"/str(record["epoch"])/str(record["round"])
    return STORE/"rounds"/str(record["round"])

def state():
    s=load(STATE,{})
    if s.get("version")!=VERSION:
        return {"version":VERSION,"round":1,"reports":[]}
    if "epoch" not in s:return s
    # Migrate only the state pointer; old reports and partially evaluated
    # plans stay at their original paths, and are never rewritten.
    n=report_number(s)
    recent=prior_reports(s)[-2:]
    path=round_dir(s)
    result={k:v for k,v in s.items() if k not in ("epoch","round","priorReports","reports")}
    result.update(round=n,reports=recent)
    if s["round"]<LEGACY_ROUNDS and (path/"plan.json").exists():
        result["legacyPath"]=str(path.relative_to(STORE))
    return result

def prepare_round(s,days):
    # A plan is immutable once started. New results enter the next round,
    # never partway through the five annual checks.
    if (round_dir(s)/"plan.json").exists():return s
    years=sorted(set(OLD_COUNTS)|{int(d["date"][:4]) for d in live_complete(days)})
    fp=fingerprint(days)
    same=bool(s.get("sourceCommit") and s.get("fingerprint")==fp and s.get("years")==years)
    return {**s,"sourceCommit":s["sourceCommit"] if same else head(),
            "fingerprint":fp,"years":years,"sameSnapshot":same,
            "startedAt":datetime.now(timezone.utc).isoformat()}

def spec_id(spec): return sha(spec)[:16]

def fixed_grid(round_no):
    # Eight predefined hypotheses are a seed library, not a research limit.
    grids=[
        ("index",("policy","prob","edge"),(0.,.25,.5),(0.,.35), (0,), (True,False)),
        ("components",("prob","edge","direct"),(0.,.25,.5),(0.,.35), (0,), (True,False)),
        ("market",("prob","edge","direct"),(0.,.25,.5),(0.,.35), (0,), (True,False)),
        ("index",("policy","prob","balanced"),(0.,.2,.4),(0.,.3), (-1,1), (False,)),
        ("components",("prob","edge","direct"),(0.,.2,.4),(0.,.3), (-1,1), (False,)),
        ("market",("prob","edge","direct"),(0.,.2,.4),(0.,.3), (-1,1), (False,)),
        ("index",("policy","balanced","edge"),(-.2,.1,.6),(-.15,.2), (0,), (True,False)),
        ("components",("balanced","edge","direct"),(-.2,.1,.6),(-.15,.2), (0,), (True,False)),
    ]
    family,mains,second,other,delta,danger=grids[round_no]
    return [dict(family=family,main=m,second=b,other=c,delta=d,danger=e)
            for m,b,c,d,e in product(mains,second,other,delta,danger)]

def prior_reports(s):
    return s.get("priorReports",[])+s.get("reports",[])

def seen_specs(s):
    # Plans, including interrupted ones, are durable. Only the same immutable
    # data snapshot is deduplicated; changed data merits fresh validation.
    seen=set()
    for path in list((STORE/"epochs").glob("*/*/plan.json"))+list((STORE/"rounds").glob("*/plan.json")):
        p=load(path,{})
        if p.get("sourceCommit")==s["sourceCommit"]:
            seen.update(p.get("specs",{}))
    return seen

def plan(s):
    directory=round_dir(s); p=directory/"plan.json"
    existing=load(p)
    if existing:
        assert existing["sourceCommit"]==s["sourceCommit"]
        return existing
    # Seed grids are optional; the exploration itself has no round limit.
    specs=fixed_grid((s["round"]-1)%GRID_COUNT) if not s.get("sameSnapshot") or s["round"]<=GRID_COUNT else []
    reports=prior_reports(s)
    parents=[]
    for report_path in reversed(reports):
        prior=load(ROOT/report_path)
        parents.extend(x["spec"] for x in prior.get("ranked",[]) if x["spec"].get("family")!="expanded" and len(parents)<8)
        if len(parents)>=8:break
    # Preserve the best development-only theory as an evolutionary parent.
    if reports:
        incumbent=load(ROOT/reports[-1])["champion"]["spec"]
        if incumbent.get("family")!="expanded":parents.insert(0,incumbent)
    if reports:
        prior=load(ROOT/reports[-1])
        best=prior["champion"]["spec"]
        # Re-evaluate the incumbent on changed data before comparing scores.
        if best.get("family")!="expanded" and prior["sourceCommit"]!=s["sourceCommit"]:specs.append(best)
        if best.get("family")!="expanded" and s["round"]%GRID_COUNT==0:
            for b,c in product((-.10,.10),(-.10,.10)):
                specs.append({**best,"second":round(best["second"]+b,2),"other":round(best["other"]+c,2)})
    seen=seen_specs(s)
    unique={spec_id(x):x for x in specs if spec_id(x) not in seen}
    # Each slice mixes exploitation with independent exploration. Never use
    # check-year scores to choose parents, parameters or the search budget.
    target=max(36,len(unique)+12)
    for attempt in range(32):
        seed_round=attempt*2
        for batch in (theory.evolve(s["round"],seed_round,parents,24),
                      theory.evolve(s["round"],seed_round+1,[],12)):
            for x in batch:
                k=spec_id(x)
                if k not in seen and k not in unique and len(unique)<target:
                    unique[k]=x
        if len(unique)>=target:break
    if len(unique)<target:
        raise RuntimeError("Unable to generate enough distinct research theories")
    result={"version":VERSION,"sourceCommit":s["sourceCommit"],
            "round":s["round"],"specs":unique}
    if s["round"]>=109:
        from integrated_research import add_candidates
        add_candidates(result,s,head(),load)
    write(p,result)
    return result

def component_features(row,h,market=False):
    # Learn from individual stored past-run components, not fixed weighted
    # recent/current/total indices. This is not a claim of raw racing records.
    out=[row[k] for k in ("field_size_strength","surface_turf","surface_dirt","surface_jump","distance_strength")]
    if not market:
        for item in (h.get("recent") or [])[:5]:
            try:
                a=[float(x)/100 for x in item.split("/")]
                if len(a)!=3: raise ValueError()
                out.extend(a+[1.])
            except (ValueError,AttributeError):
                out.extend([.5,.5,.5,0.])
        while len(out)<25: out.extend([.5,.5,.5,0.])
        out.extend(row[k] for k in ("current_run","current_flow","current_power"))
    out.append(row["estimated_popularity_strength"])
    # Explicit availability flags avoid pretending absent historical factors
    # were observed. Market-only uses expected rank and race context.
    return out

def features(day,r,training=False):
    pre=unified.pre_race(r)
    if training:
        pre["result"]=r["result"]
        pre["modelMeta"]["nonStarters"]=(r.get("modelMeta") or {}).get("nonStarters",[])
    rows=race_feature_rows(day,pre)
    hs={int(h["no"]):h for h in pre["modelMeta"]["indexDetail"].get("horses",[])}
    if not rows: raise ValueError(f"Missing pre-race features {r['raceId']}")
    for row in rows:
        h=hs[int(row["horse_number"])]
        row["components"]=component_features(row,h)
        row["market"]=component_features(row,h,True)
    return rows

class Model:
    def __init__(self,families):
        self.families=set(families)
        self.ensemble="ensemble" in self.families
        if self.ensemble:self.families=(self.families-{"ensemble"})|{"index","components","market"}
        self.base=None;self.other={}
    def fit(self,rows):
        self.base=D3Model().fit(rows)
        for fam in self.families-{"index"}:
            x=np.asarray([r[fam] for r in rows])
            # Direct model learns a capped realized return (including zero
            # losses) alongside win/top3 probabilities, using earlier days.
            w=HistGradientBoostingClassifier(max_iter=100,max_leaf_nodes=12,min_samples_leaf=50,l2_regularization=12,random_state=51)
            p=HistGradientBoostingClassifier(max_iter=100,max_leaf_nodes=12,min_samples_leaf=50,l2_regularization=12,random_state=52)
            v=HistGradientBoostingRegressor(max_iter=90,max_leaf_nodes=10,min_samples_leaf=70,l2_regularization=15,random_state=53)
            w.fit(x,[r["is_winner"] for r in rows]);p.fit(x,[r["is_top3"] for r in rows])
            v.fit(x,[min(10.,r["win_payout_multiple"]) for r in rows])
            self.other[fam]=(w,p,v)
        return self
    def score(self,rows):
        base=self.base.score_race(rows) if self.base else legacy_fallback_scores(rows)
        for r in base:r["direct_ev"]=r["d3_ev"]
        result={"index":base}
        for fam in self.families-{"index"}:
            if fam not in self.other:
                result[fam]=base
                continue
            w,p,v=self.other[fam];x=np.asarray([r[fam] for r in rows])
            win=np.clip(w.predict_proba(x)[:,1],1e-8,1);win/=win.sum()
            place=np.clip(p.predict_proba(x)[:,1],1e-8,1);place=np.clip(place*min(3,len(place))/place.sum(),1e-8,.999)
            direct=np.maximum(v.predict(x),0.)
            out=[]
            for i,r in enumerate(base):
                q=dict(r);edge=float(win[i])/max(r["d3_market_prob"],1e-8)
                ev=float(win[i])*r["d3_expected_payout_multiple"]
                q.update(d3_win_prob=float(win[i]),d3_top3_prob=float(place[i]),d3_edge=edge,
                         d3_payout_ev=ev,d3_ev=max(.8*edge,1e-9)**.7*max(ev,1e-9)**.3,direct_ev=float(direct[i]))
                out.append(q)
            result[fam]=out
        if self.ensemble:result["ensemble"]=theory.blend(result)
        return result

def choose(scored,danger,n,spec):
    if spec.get("grammar"):return theory.choose(scored,danger,n,spec)
    pool=[r for r in scored if not spec["danger"] or int(r["horse_number"]) not in danger]
    n=min(len(pool),max(3,n+spec["delta"]))
    if n<3: raise ValueError("Insufficient pool")
    best=max(r["d3_win_prob"] for r in pool)
    main_mode=spec["main"]
    if main_mode=="policy":
        main=choose_main(pool,[int(r["horse_number"]) for r in pool],D3Policy())
    else:
        candidates=[r for r in pool if r["d3_win_prob"]>=best*(.5 if main_mode=="edge" else .6 if main_mode=="direct" else .7 if main_mode=="balanced" else 0)]
        def main_score(r):
            if main_mode=="prob":return r["d3_win_prob"]
            if main_mode=="edge":return r["d3_ev"]
            if main_mode=="direct":return r["direct_ev"]
            return r["d3_ev"]*math.sqrt(r["d3_win_prob"])*r["d3_top3_prob"]**.25
        main=int(max(candidates,key=lambda r:(main_score(r),r["d3_win_prob"],-int(r["horse_number"])))["horse_number"])
    others=[r for r in pool if int(r["horse_number"])!=main]
    def merit(r,alpha):
        return r["d3_top3_prob"]/max(.005,r["d3_market_prob"])**alpha
    second=int(max(others,key=lambda r:(merit(r,spec["second"]),r["d3_win_prob"],-int(r["horse_number"])))["horse_number"])
    opp=sorted((r for r in others if int(r["horse_number"])!=second),
               key=lambda r:(-merit(r,spec["other"]),-r["d3_win_prob"],int(r["horse_number"])))[:n-2]
    p={"axes":[main,second],"opponents":[int(r["horse_number"]) for r in opp],
       "excluded":sorted(danger) if spec["danger"] else []}
    settlement.main_horse(p)
    return p

def original_pool(r):
    meta=r.get("modelMeta") or {}
    base=(meta.get("unifiedMain") or {}).get("basePrediction") or r["prediction"]
    danger=(meta.get("labProduction") or {}).get("originalDanger",r.get("danger") or [])
    return 2+len(base["opponents"]),set(danger)

def evaluate(s,p,year):
    specs={k:x for k,x in p["specs"].items() if x.get("family")!="expanded"};days=read_year(s["sourceCommit"],year)
    totals={k:old.bucket() for k in ("baseline",*specs)}
    monthly=defaultdict(lambda:{k:old.bucket() for k in totals})
    training=[];model=Model(x["family"] for x in specs.values());last_fit=-12;count=0
    for i,d in enumerate(days):
        day=d["date"]
        if count>=MIN_TRAIN and i-last_fit>=12:
            assert all(r["date"]<day for r in training)
            model=Model(x["family"] for x in specs.values()).fit(training)
            last_fit=i
        pending=[]
        for r in d["races"]:
            if excluded(r):continue
            result=r["result"];legacy.validate_result_payload(result,r["raceId"])
            rows=features(day,r);scored=model.score(rows)
            n,danger=original_pool(r)
            picks={"baseline":r["prediction"],**{k:choose(scored[x["family"]],danger,n,x) for k,x in specs.items()}}
            for k,pred in picks.items():
                old.add(totals[k],pred,result);old.add(monthly[day[:7]][k],pred,result)
            pending.extend(features(day,r,True))
        # No result from this date is used by predictions for any race this date.
        training.extend(pending);count+=len({r["race_id"] for r in pending})
        if i%10==0:print("RESEARCH",s["round"],day,totals["baseline"]["n"],flush=True)
    assert all(t["n"]==totals["baseline"]["n"] and t["winStake"]==totals["baseline"]["winStake"] for t in totals.values())
    out={"version":VERSION,"sourceCommit":s["sourceCommit"],"year":year,
         "raceCount":sum(len(d["races"]) for d in days),"totals":totals,"monthly":monthly}
    write(round_dir(s)/f"{year}.json",out)
    print("YEAR DONE",year,totals["baseline"]["n"],flush=True)

def summarize(s,p):
    reports={y:load(round_dir(s)/f"{y}.json") for y in s["years"]}
    for y,d in reports.items():assert d["version"]==VERSION and d["sourceCommit"]==s["sourceCommit"]
    if any(x.get("family")=="expanded" for x in p["specs"].values()):
        from integrated_research import merge_results
        merge_results(s,p,reports,read_year,old,ROOT,round_dir(s))
    def agg(k,years):
        t=old.bucket()
        for y in years:
            for a,v in reports[y]["totals"][k].items():t[a]+=v
        return {**t,**old.ratios(t)}
    dev=[y for y in s["years"] if y in DEV];check=[y for y in s["years"] if y not in DEV]
    bd=agg("baseline",dev);bc=agg("baseline",check)
    records=[]
    for k,spec in p["specs"].items():
        a=agg(k,dev);b=agg(k,check)
        yearly={str(y):{**reports[y]["totals"][k],**old.ratios(reports[y]["totals"][k])} for y in s["years"]}
        # Maximize both actual ROIs while penalizing year instability and jackpot
        # dependence. Check years are displayed, never used in ranking.
        delta=[a[m]-bd[m] for m in ("winROI","triROI")]
        robust=[a[m]-bd[m] for m in ("winCappedROI","triCappedROI")]
        worst=min(yearly[str(y)][m]-old.ratios(reports[y]["totals"]["baseline"])[m] for y in dev for m in ("winROI","triROI"))
        score=min(delta)+.15*min(robust)+.10*min(0,worst)
        records.append({"id":k,"spec":spec,"score":score,"development":a,"check":b,"yearly":yearly,
                        "gate":all(a[m]>=bd[m] and b[m]>=bc[m] for m in METRICS)})
    records.sort(key=lambda x:(-x["score"],x["id"]))
    champion=records[0]
    if prior_reports(s):
        prior=load(ROOT/prior_reports(s)[-1])
        previous=prior["champion"]
        if previous["spec"].get("family")!="expanded" and prior["sourceCommit"]==s["sourceCommit"] and previous["score"]>champion["score"]:champion=previous
    report={"version":VERSION,"sourceCommit":s["sourceCommit"],"round":s["round"],
            **({"legacyPath":s["legacyPath"]} if s.get("legacyPath") else {}),
            "candidateCount":len(records),"developmentYears":dev,"checkYears":check,
            "baseline":{"development":bd,"check":bc},"champion":champion,
            "ranked":records,"notUnseenHoldout":True,"productionPromoted":False}
    path=round_dir(s)/"report.json";write(path,report)
    s["reports"]=(s.get("reports",[])+[str(path.relative_to(ROOT))])[-2:]
    finished=s["round"];s["round"]+=1;s.pop("legacyPath",None)
    write(STORE/"latest.json",report);write(STATE,s)
    print("ROUND DONE",finished,"champion",champion["id"],"gate",champion["gate"],flush=True)

def shadow():
    """Freeze one finalist, then record genuinely future-day picks before results.
    No automatic promotion from retrospective data; one fixed trial at a time.
    """
    latest=load(STORE/"latest.json")
    if not latest:return
    path=STORE/"shadow"/"trial.json";trial=load(path)
    if not trial:
        champion=latest["champion"]
        # A shadow experiment is allowed even if the retrospective gate failed,
        # but never represents production adoption.
        trial={"version":VERSION,"id":champion["id"],"spec":champion["spec"],
               "startedAt":datetime.now(timezone.utc).isoformat(),"productionPromoted":False}
        write(path,trial)
    days=live_data();today=datetime.now(JST).date().isoformat()
    directory=STORE/"shadow"/"days"
    directory.mkdir(parents=True,exist_ok=True)
    by_date={d["date"]:d for d in days}
    # Settle immutable snapshots against official later results.
    for file in sorted(directory.glob("*.json")):
        snap=load(file)
        if snap.get("settled"):continue
        d=by_date.get(snap["date"])
        if not d or not complete_day(d):continue
        lookup={r["raceId"]:r for r in d["races"]}
        if not set(snap["picks"])<=set(lookup):
            print("SHADOW unresolved canceled/missing race",snap["date"],flush=True);continue
        a=old.bucket();b=old.bucket()
        for rid,item in snap["picks"].items():
            r=lookup[rid];legacy.validate_result_payload(r["result"],rid)
            old.add(a,item["baseline"],r["result"]);old.add(b,item["candidate"],r["result"])
        snap.update(settled=True,baseline=a,candidate=b,settledAt=datetime.now(timezone.utc).isoformat())
        write(file,snap)
    # Only dates strictly after JST today, not today's partially-run card.
    for d in days:
        day=d["date"];file=directory/(day+".json")
        if day<=today or file.exists() or not d.get("races") or any(r.get("result") for r in d["races"]):continue
        train=[]
        for prior in live_complete(days):
            if prior["date"]>=day or prior["date"]>=today or prior["date"][:4]!=day[:4]:continue
            for r in prior["races"]:
                if not excluded(r):train.extend(features(prior["date"],r,True))
        model=Model([trial["spec"]["family"]])
        if len({r["race_id"] for r in train})>=MIN_TRAIN:model.fit(train)
        picks={}
        for r in d["races"]:
            if excluded(r):continue
            rows=features(day,r);p=r["prediction"];n=2+len(p["opponents"])
            cand=choose(model.score(rows)[trial["spec"]["family"]],set(r.get("danger") or []),n,trial["spec"])
            picks[r["raceId"]]={"baseline":p,"candidate":cand}
        if picks:
            write(file,{"version":VERSION,"trialId":trial["id"],"date":day,"recordedAt":datetime.now(timezone.utc).isoformat(),
                        "picks":picks,"settled":False})
            print("SHADOW FROZEN",day,len(picks),flush=True)
    a=old.bucket();b=old.bucket();n=0
    for file in sorted(directory.glob("*.json")):
        snap=load(file)
        if snap.get("settled"):
            n+=1
            for k in a:a[k]+=snap["baseline"][k];b[k]+=snap["candidate"][k]
    write(STORE/"shadow"/"summary.json",{"trialId":trial["id"],"dates":n,"races":a["n"],
          "baseline":{**a,**old.ratios(a)},"candidate":{**b,**old.ratios(b)},
          "enoughForReview":n>=30 and a["n"]>=1000,"productionPromoted":False})

def run():
    s=state();days=live_data()
    s=prepare_round(s,days);write(STATE,s)
    # Prospective trials remain independent of continuous historical search.
    from promotion_gate import tick
    tick(days)
    p=plan(s);directory=round_dir(s)
    year=next((y for y in s["years"] if not (directory/f"{y}.json").exists()),None)
    if year is not None:evaluate(s,p,year)
    else:summarize(s,p)

def active():
    # A completed round always has a successor, even on weekdays.
    return True

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--active",action="store_true");p.add_argument("--shadow-only",action="store_true")
    a=p.parse_args()
    if a.active:print("true" if active() else "false")
    elif a.shadow_only:
        from promotion_gate import tick
        tick(live_data())
    else:run()
