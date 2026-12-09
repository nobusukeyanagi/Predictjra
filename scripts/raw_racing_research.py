#!/usr/bin/env python3
"""Separate experimental baseline using earlier raw results, not existing indices.
No promotion, no changes to public predictions, no current-race result fields.
"""
from __future__ import annotations
import math,re
from collections import defaultdict
from datetime import date
import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
import raw_racing_data as raw
import logic_lab as old

def num(v):
    try:
        f=float(v);return f if math.isfinite(f) else math.nan
    except (TypeError,ValueError):return math.nan
def clock(v):
    try:
        return 60*float(v.split(":")[0])+float(v.split(":")[1]) if ":" in v else num(v)
    except (ValueError,AttributeError):return math.nan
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
        sec=clock(r.get("time",""));dist=num(r.get("distance_m"))
        pass_order=[int(x) for x in re.findall(r"\d+",r.get("passing_order",""))]
        out.extend([num(r.get("finish_position")),sec,dist,dist/sec if sec>0 else math.nan,
                    num(r.get("last_3f")),num(r.get("weight_carried")),num(r.get("popularity")),num(r.get("win_odds")),
                    pass_order[0] if pass_order else math.nan,pass_order[-1] if pass_order else math.nan,
                    float("芝" in r.get("surface","")),float("ダ" in r.get("surface","")),
                    float("障" in r.get("surface","")),float(r.get("track_condition","")=="良"),
                    (date.fromisoformat(day)-date.fromisoformat(r["date"])).days])
    out.extend([math.nan]*(15*(5-len(rows))))
    return out
def evaluate():
    coverage=raw.load(raw.STORE/"coverage.json",{})
    prior=raw.load(raw.STORE/"research.json",{})
    if not coverage or prior.get("fingerprint")==coverage.get("fingerprint"):return
    history=defaultdict(list);training=[];wins=[];places=[];last_fit=-12;model=None
    totals={};counts=defaultdict(lambda:{"races":0,"rawHistoryRunners":0,"runners":0,"coldStartRaces":0})
    for i,(day,races) in enumerate(raw.expected_days().items()):
        year=day[:4]
        if len(training)>=2500 and i-last_fit>=12:
            x=np.asarray(training[-60000:],dtype=float)
            w=HistGradientBoostingClassifier(max_iter=65,max_leaf_nodes=12,min_samples_leaf=70,l2_regularization=12,random_state=21)
            p=HistGradientBoostingClassifier(max_iter=65,max_leaf_nodes=12,min_samples_leaf=70,l2_regularization=12,random_state=22)
            w.fit(x,wins[-len(x):]);p.fit(x,places[-len(x):]);model=(w,p);last_fit=i
        bucket=totals.setdefault(year,{k:old.bucket() for k in ("baseline","raw_probability")})
        pending=[]
        for race in races:
            if old.excluded(race) or not race.get("prediction"):continue
            hs=(race.get("modelMeta") or {}).get("indexDetail",{}).get("horses",[])
            if len(hs)<3:continue
            xx=[features(day,race,h,history) for h in hs]
            result=race["result"]
            winning={int(n) for n in result["places"][0]};top={int(n) for g in result["places"][:3] for n in g}
            pred=race["prediction"]
            picks=pred
            if model:
                w,p=model;pw=w.predict_proba(np.asarray(xx))[:,1];pp=p.predict_proba(np.asarray(xx))[:,1]
                main=max(range(len(hs)),key=lambda j:(pw[j],-int(hs[j]["no"])))
                others=sorted((j for j in range(len(hs)) if j!=main),key=lambda j:(-pp[j],-pw[j],int(hs[j]["no"])))
                n=min(len(hs),2+len(pred["opponents"]))
                chosen=[int(hs[j]["no"]) for j in [main]+others[:n-1]]
                picks={"axes":chosen[:2],"opponents":chosen[2:],"excluded":[]}
            else:counts[year]["coldStartRaces"]+=1
            old.add(bucket["baseline"],pred,result);old.add(bucket["raw_probability"],picks,result)
            counts[year]["races"]+=1;counts[year]["runners"]+=len(hs);counts[year]["rawHistoryRunners"]+=sum(x[6]>0 for x in xx)
            non={int(n) for n in (race.get("modelMeta") or {}).get("nonStarters",[])}
            pending.extend((x,int(h["no"]) in winning,int(h["no"]) in top) for x,h in zip(xx,hs) if int(h["no"]) not in non)
        # Only after all predictions for a date: append result facts and labels.
        for x,w,p in pending:training.append(x);wins.append(w);places.append(p)
        for rec in raw.read_day(day).values():
            if rec.get("conflicts"):continue
            for r in rec.get("rows",{}).values():
                if r.get("date")==day and r.get("horse_name") and r.get("horse_id") and raw.integer(r.get("finish_position")) is not None:
                    history[raw.name(r["horse_name"])].append(r)
        if i%25==0:print("RAW RESEARCH",day,flush=True)
    result={"version":1,"fingerprint":coverage["fingerprint"],"updatedAt":raw.now(),"experimental":True,
            "years":{y:{**counts[y],**{k:{**t,**old.ratios(t)} for k,t in b.items()}} for y,b in totals.items()}}
    raw.write(raw.STORE/"research.json",result)
    print("RAW RESEARCH DONE",flush=True)

if __name__=="__main__":evaluate()
