#!/usr/bin/env python3
"""Chronological paired research. Never writes live predictions or race facts."""
from __future__ import annotations
import argparse, json, math, subprocess
from collections import defaultdict
from itertools import product
from pathlib import Path
from datetime import datetime, timezone
import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from core.json_io import read_json, write_json
import settlement_rules as settlement
from single_win_d2 import race_feature_rows
from single_win_d3 import D3Model, D3Policy, choose_main, legacy_fallback_scores
import unified_main as unified
import update_races as legacy

ROOT=Path(__file__).resolve().parents[1]
STORE=ROOT/"data/history_cache/logic_lab"
VERSION="roles-v1"
YEARS=(2022,2023,2024,2025,2026)
COUNTS=dict(zip(YEARS,(3456,3456,3454,3455,3270)))
CUTOFF="2026-12-07"
REFIT=12
MIN_TRAIN=180
FACTORS=("last_market_strength","recent3_market_strength","recent5_market_strength",
"horse_market_mean_strength","market_trend_strength","market_stability_strength",
"surface_market_strength","distance_market_strength","surface_distance_market_strength",
"last_finish_strength","recent_finish_strength","last_odds_strength","recent3_odds_strength",
"recent5_odds_strength","best5_odds_strength","odds_trend_strength","surface_odds_strength",
"surface_distance_odds_strength","history_count","surprise_strength","jockey_market_strength",
"trainer_market_strength","jockey_surface_market_strength","trainer_surface_market_strength",
"age_strength","carried_change_strength","class_fit_strength","layoff_strength",
"last_lowpop_win","handicap_rebound_risk")
# Fixed experiment grid, same ticket count. Independent ability model does not
# consume the handcrafted time/flow/power or total indices.
GRID=[dict(family=f,danger=d,pool=p,main=m,tri=t)
      for f,d,p,m,t in product(("index","independent"),(True,False),("restricted","open"),
                              ("win","value","balanced"),(0.,.35,.7))]

def key(s):
    return f"{s['family']}-{'exclude' if s['danger'] else 'allow'}-{s['pool']}-{s['main']}-tri{s['tri']:.2f}"

def load(p): return read_json(p)

def write(p,obj):
    write_json(p,obj,indent=2)

def source(commit,path):
    return json.loads(subprocess.check_output(["git","show",f"{commit}:{path}"],cwd=ROOT))

def read_year(commit,year):
    if year==2026:
        days=[d for d in source(commit,"data/races.json")["days"] if d["date"].startswith("2026-") and d["date"]<=CUTOFF]
    else:
        e=next(e for e in source(commit,"data/history_years/index.json")["years"] if int(e["year"])==year)
        days=[d for n in e["files"] for d in source(commit,"data/history_years/"+n)["days"]]
    ids=[r["raceId"] for d in days for r in d["races"]]
    if len(ids)!=len(set(ids)) or len(ids)!=COUNTS[year] or len(days)!=len({d["date"] for d in days}):
        raise ValueError(f"Coverage error {year}: {len(ids)}")
    return sorted(days,key=lambda d:d["date"])

def excluded(r):
    return r.get("predictionDisabled") is True or "新馬" in str(r.get("raceName","")) or r.get("predictionDisabledReason")=="新馬戦"

def features(day,r,training=False):
    pre=unified.pre_race(r)
    if training:
        pre["result"]=r["result"]
        pre["modelMeta"]["nonStarters"]=(r.get("modelMeta") or {}).get("nonStarters",[])
    rows=race_feature_rows(day,pre)
    horses={int(h["no"]):h for h in pre["modelMeta"]["indexDetail"].get("horses",[])}
    for row in rows:
        factors=horses[int(row["horse_number"])].get("popularityFactors") or {}
        row["raw_factor_count"]=sum(k in factors for k in FACTORS)
        row["raw_features"]=[float(factors[k])/100 if k in factors else .5 for k in FACTORS]+[
            row[k] for k in ("field_size_strength","surface_turf","surface_dirt","surface_jump","distance_strength")]
    return rows

class Independent:
    def __init__(self):
        self.win=HistGradientBoostingClassifier(max_iter=110,max_leaf_nodes=12,l2_regularization=10,min_samples_leaf=45,random_state=47)
        self.place=HistGradientBoostingClassifier(max_iter=110,max_leaf_nodes=12,l2_regularization=10,min_samples_leaf=45,random_state=49)
    def fit(self,rows):
        x=np.asarray([r["raw_features"] for r in rows])
        self.win.fit(x,[r["is_winner"] for r in rows])
        self.place.fit(x,[r["is_top3"] for r in rows])
        return self
    def score(self,base):
        x=np.asarray([r["raw_features"] for r in base])
        w=np.clip(self.win.predict_proba(x)[:,1],1e-8,1)
        w=w/w.sum()
        p=np.clip(self.place.predict_proba(x)[:,1],1e-8,1)
        p=np.clip(p*min(3,len(p))/p.sum(),1e-8,.999)
        out=[]
        for i,r in enumerate(base):
            # Shared historical payout/market prior; independent ability estimate.
            q=dict(r)
            q["d3_win_prob"]=float(w[i]); q["d3_top3_prob"]=float(p[i])
            edge=float(w[i])/max(r["d3_market_prob"],1e-7)
            ev=float(w[i])*r["d3_expected_payout_multiple"]
            q["d3_edge"]=edge;q["d3_payout_ev"]=ev
            q["d3_ev"]=max(.8*edge,1e-9)**.7*max(ev,1e-9)**.3
            out.append(q)
        return out

def choose(scored,danger,n,spec):
    allowed=[r for r in scored if not spec["danger"] or int(r["horse_number"]) not in danger]
    # Independent family ranks by learned probability rather than total index.
    rank=lambda r:(-r["d3_top3_prob"],-r["d3_win_prob"],int(r["horse_number"])) if spec["family"]=="independent" else (-r["_total"],-r["_recent"],int(r["horse_number"]))
    ordered=sorted(allowed,key=rank)
    if len(ordered)<n or n<3: raise ValueError("Candidate pool incomplete")
    pool=ordered[:n] if spec["pool"]=="restricted" else ordered
    best=max(r["d3_win_prob"] for r in pool)
    if spec["main"]=="win":
        score=lambda r:r["d3_win_prob"]
    elif spec["main"]=="value":
        pool_main=[r for r in pool if r["d3_win_prob"]>=.5*best]
        score=lambda r:r["d3_ev"]
    else:
        pool_main=[r for r in pool if r["d3_win_prob"]>=.65*best]
        score=lambda r:r["d3_ev"]*math.sqrt(r["d3_win_prob"])*r["d3_top3_prob"]**.25
    main=int(max(pool if spec["main"]=="win" else pool_main,key=lambda r:(score(r),r["d3_win_prob"],-int(r["horse_number"])))["horse_number"])
    others=sorted((r for r in pool if int(r["horse_number"])!=main),
        key=lambda r:(-r["d3_top3_prob"]/max(r["d3_market_prob"],.005)**spec["tri"],-r["d3_win_prob"],int(r["horse_number"])))
    p={"axes":[main,int(others[0]["horse_number"])],"opponents":[int(r["horse_number"]) for r in others[1:n-1]],
       "excluded":sorted(danger) if spec["danger"] else []}
    settlement.main_horse(p)
    assert len(p["opponents"])==n-2
    return p

def bucket():
    return dict(n=0,win=0,tri=0,winStake=0,triStake=0,winHits=0,triHits=0,winCapped=0,triCapped=0)

def add_many(p,result,*buckets):
    """Calculate a prediction's settlement once, then update every target."""
    _,w,v=settlement.amounts(p,result)
    ws,ts=100,600*len(p["opponents"])
    wh,th=int(w>0),int(v>0)
    wc,tc=min(w,10*ws),min(v,30*ts)
    for t in buckets:
        t["n"]+=1;t["win"]+=w;t["tri"]+=v;t["winStake"]+=ws;t["triStake"]+=ts
        t["winHits"]+=wh;t["triHits"]+=th
        t["winCapped"]+=wc;t["triCapped"]+=tc

def add(t,p,result):
    add_many(p,result,t)

def ratios(t):
    return dict(winROI=100*t["win"]/max(1,t["winStake"]),triROI=100*t["tri"]/max(1,t["triStake"]),
                winCappedROI=100*t["winCapped"]/max(1,t["winStake"]),triCappedROI=100*t["triCapped"]/max(1,t["triStake"]))

def evaluate(commit,year):
    days=read_year(commit,year)
    training=[];model=None;ind=None;last_fit=-REFIT;train_count=0
    totals={k:bucket() for k in ["baseline",*[key(s) for s in GRID]]}
    monthly=defaultdict(lambda:{k:bucket() for k in totals})
    factors=rows_count=cold=0
    for i,d in enumerate(days):
        day=d["date"]
        if train_count>=MIN_TRAIN and i-last_fit>=REFIT:
            assert all(r["date"]<day for r in training)
            model=D3Model().fit(training)
            ind=Independent().fit(training)
            last_fit=i
        pending=[]
        for r in d["races"]:
            if excluded(r): continue
            result=r["result"]
            legacy.validate_result_payload(result,r["raceId"])
            rows=features(day,r)
            if not rows: raise ValueError("Missing pre-race features "+r["raceId"])
            rows_count+=len(rows);factors+=sum(x["raw_factor_count"] for x in rows)
            base=model.score_race(rows) if model else legacy_fallback_scores(rows)
            # Cold start is identical for both families, reported explicitly.
            independent=ind.score(base) if ind else base
            cold+=int(ind is None)
            danger=set(int(x) for x in r.get("danger",[]))
            n=2+len(r["prediction"]["opponents"])
            picks={"baseline":r["prediction"]}
            for spec in GRID:
                picks[key(spec)]=choose(base if spec["family"]=="index" else independent,danger,n,spec)
            for k,p in picks.items():
                add_many(p,result,totals[k],monthly[day[:7]][k])
            pending.extend(features(day,r,training=True))
        # The full target date is scored before its labels enter training.
        training.extend(pending)
        train_count+=len({r["race_id"] for r in pending})
        if i%10==0: print("DATE",year,day,"predicted",totals["baseline"]["n"],flush=True)
    for k,t in totals.items():
        assert (t["n"],t["winStake"],t["triStake"])==tuple(totals["baseline"][a] for a in ("n","winStake","triStake")),k
    report={"version":VERSION,"sourceCommit":commit,"year":year,"raceCount":COUNTS[year],"predictedCount":totals["baseline"]["n"],
            "coldStartRaces":cold,"factorCoverage":factors/max(1,rows_count*len(FACTORS)),
            "totals":{k:{**t,**ratios(t)} for k,t in totals.items()},
            "monthly":{m:{k:{**t,**ratios(t)} for k,t in v.items()} for m,v in monthly.items()}}
    write(STORE/f"{year}.json",report)
    print("YEAR COMPLETE",year,report["predictedCount"],"factorCoverage",report["factorCoverage"],flush=True)

def summarize(commit):
    data={y:load(STORE/f"{y}.json") for y in YEARS}
    for y,d in data.items():
        assert d["sourceCommit"]==commit and d["version"]==VERSION and d["raceCount"]==COUNTS[y]
    def aggregate(k,years):
        t=bucket()
        for y in years:
            for a in t: t[a]+=data[y]["totals"][k][a]
        return {**t,**ratios(t)}
    # Selection period is 2022-24; 2025-26 are separate chronological checks.
    # These years have already been inspected in previous research, not truly unseen.
    dev=(2022,2023,2024);check=(2025,2026)
    bdev=aggregate("baseline",dev);bcheck=aggregate("baseline",check)
    records=[]
    for spec in GRID:
        k=key(spec);a=aggregate(k,dev);b=aggregate(k,check)
        # Balance percentage-point changes, not yen volume or a single jackpot.
        score=min(a["winROI"]-bdev["winROI"],a["triROI"]-bdev["triROI"])
        records.append({"id":k,"spec":spec,"development":a,"check":b,"score":score,
                        "yearly":{str(y):data[y]["totals"][k] for y in YEARS}})
    records.sort(key=lambda x:(-x["score"],x["id"]))
    chosen=records[0]
    # No automatic adoption from retrospective results. A fixed finalist can
    # later be shadow-tested on genuinely future races, with paired actual payouts.
    gate=all(chosen["development"][m]>=bdev[m] and chosen["check"][m]>=bcheck[m]
             for m in ("winROI","triROI","winCappedROI","triCappedROI"))
    report={"version":VERSION,"sourceCommit":commit,"complete":True,"candidateCount":len(GRID),
            "selectionYears":list(dev),"checkYears":list(check),"notUnseenHoldout":True,
            "baseline":{"development":bdev,"check":bcheck,"yearly":{str(y):data[y]["totals"]["baseline"] for y in YEARS}},
            "factorCoverage":{str(y):data[y]["factorCoverage"] for y in YEARS},
            "finalist":chosen,"retrospectiveGatePassed":gate,"productionPromoted":False,
            "ranked":records,"generatedAt":datetime.now(timezone.utc).isoformat()}
    write(STORE/"report.json",report)
    print("FINALIST",chosen["id"],"development",chosen["development"],"check",chosen["check"],"gate",gate,flush=True)

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--source",required=True)
    p.add_argument("--year",type=int,choices=YEARS)
    p.add_argument("--summary",action="store_true")
    a=p.parse_args()
    if a.summary:summarize(a.source)
    elif a.year:evaluate(a.source,a.year)
    else:p.error("year or summary required")

if __name__=="__main__":main()
