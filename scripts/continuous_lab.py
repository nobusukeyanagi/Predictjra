#!/usr/bin/env python3
"""Bounded ongoing research, durable checkpoints, and immutable prospective trials.

Research never changes public race picks. All target-date predictions are made
without result/nonstarter labels. Development rankings never use check years.
"""
from __future__ import annotations
import argparse, hashlib, json, math, subprocess, sys
from importlib.metadata import version as package_version, PackageNotFoundError
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from itertools import product
from pathlib import Path
from time import perf_counter
import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
from core.schema_versions import CONTINUOUS_RESEARCH_VERSION
from core.research_runtime import identity as runtime_identity, verify_plan as verify_frozen_plan
from core.prediction_fingerprint import PredictionFingerprint
import logic_lab as old
import research_period as extension
from core.policy import (BASE_RESEARCH_START, BASE_RESEARCH_YEARS, LIVE_HISTORY_START, METRICS, MIN_TRAIN_RACES,
                         REFIT_DATES, CATEGORY_SIZE, ELITE_LIMIT, RESEARCH_CATEGORIES, research_year, validation_year)
from core.research_metrics import mean_roi, research_score, ranked_for_research, best_for_research
import theory_lab as theory
import unified_main as unified
import settlement_rules as settlement
from single_win_d2 import race_feature_rows
from single_win_d3 import D3Model, D3Policy, choose_main, legacy_fallback_scores
import update_races as legacy

ROOT=old.ROOT
STORE=ROOT/"data/history_cache/continuous_lab"
STATE=STORE/"state.json"
VERSION=CONTINUOUS_RESEARCH_VERSION
LEGACY_ROUNDS=8
GRID_COUNT=8
MIN_TRAIN=MIN_TRAIN_RACES
JST=timezone(timedelta(hours=9))
DEV=BASE_RESEARCH_YEARS
OLD_COUNTS={2022:3456,2023:3456,2024:3454,2025:3455}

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
    return sorted([d for d in days if d["date"]>=f"{LIVE_HISTORY_START}-01-01" and complete_day(d)],key=lambda d:d["date"])

def fingerprint(days):
    # Include every stored input used by features, original pools and settlement.
    # Order races by ID so a harmless change in array order does not invalidate.
    return sha([(d["date"],sorted(d["races"],key=lambda r:r["raceId"])) for d in live_complete(days)])

def historical_fingerprint(commit,years):
    # Git tree identities capture corrections even if counts and years stay fixed.
    # Include only verified extension years, not the unfinished acquisition tree.
    paths=["data/history_years"]
    extra=[y for y in years if y<BASE_RESEARCH_START]
    if extra:
        paths.append(extension.INDEX)
        paths.extend(f"{extension.REL}/{y}" for y in extra)
        paths.append(f"{extension.REL}/prior/pairs")
    return hashlib.sha256(subprocess.check_output(
        ["git","ls-tree",commit,"--",*paths],cwd=ROOT)).hexdigest()

def research_manifest(commit):
    # The new runtime contract is verified on every subsequent slice.
    code=subprocess.check_output(["git","ls-tree","-r",commit,"--","scripts","requirements.txt"],cwd=ROOT,text=True)
    entries={}
    for line in code.splitlines():
        meta,path=line.split("\t",1)
        if path=="requirements.txt" or (path.endswith(".py") and not Path(path).name.startswith("test_")):
            entries[path]=meta.split()[2]
    packages={}
    for name in ("numpy","scipy","scikit-learn","pandas","joblib","threadpoolctl"):
        try:packages[name]=package_version(name)
        except PackageNotFoundError:packages[name]=None
    return {"version":2,"codeCommit":commit,"codeFingerprint":sha(entries),"runtime":runtime_identity(ROOT),
            "python":sys.version.split()[0],"packages":packages,
            "policy":{"developmentStart":BASE_RESEARCH_START,"minTrain":MIN_TRAIN,
                      "refitDates":REFIT_DATES,"categorySize":CATEGORY_SIZE,
                      "categories":list(RESEARCH_CATEGORIES),"metrics":list(METRICS)}}


def read_year(commit,year):
    if year>=LIVE_HISTORY_START:
        days=[d for d in live_complete(old.source(commit,"data/races.json")["days"]) if int(d["date"][:4])==year]
    elif year<BASE_RESEARCH_START:
        e=old.source(commit,extension.INDEX)["years"][str(year)]
        assert e["raceCount"]==extension.COUNTS[year]
        days=[d for path in e["files"] for d in old.source(commit,path)["days"]]
    else:
        e=next(e for e in old.source(commit,"data/history_years/index.json")["years"] if int(e["year"])==year)
        days=[d for n in e["files"] for d in old.source(commit,"data/history_years/"+n)["days"]]
    ids=[r["raceId"] for d in days for r in d["races"]]
    assert len(ids)==len(set(ids)) and len(days)==len({d["date"] for d in days})
    if year<LIVE_HISTORY_START: assert len(ids)==(extension.COUNTS[year] if year<BASE_RESEARCH_START else OLD_COUNTS[year])
    if year==LIVE_HISTORY_START: assert len(ids)>=3270
    if not days:raise ValueError(f'No completed race dates for research year {year}')
    if any(int(d['date'][:4])!=year for d in days):raise ValueError(f'Mixed year data in research year {year}')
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
    years=sorted(set(OLD_COUNTS)|set(extension.ready_years(ROOT))|{int(d["date"][:4]) for d in live_complete(days)})
    commit=head()
    fp=fingerprint(days)
    historical=historical_fingerprint(commit,years)
    same=bool(s.get("sourceCommit") and s.get("fingerprint")==fp and
              s.get("historicalFingerprint")==historical and s.get("years")==years)
    manifest=research_manifest(commit)
    from core.policy import category_size
    manifest.setdefault("policy",{})["categorySize"]=category_size(s["round"])
    manifest["policy"]["developmentStart"]=min(y for y in years if research_year(y))
    return {**s,"sourceCommit":s["sourceCommit"] if same else commit,
            "fingerprint":fp,"historicalFingerprint":historical,"years":years,"sameSnapshot":same,
            "researchManifest":manifest,"startedAt":datetime.now(timezone.utc).isoformat()}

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

def seen_specs(s,effective=None,index_effective=None,raw_commit=None):
    # Plans, including interrupted ones, are durable. Only the same immutable
    # data snapshot is deduplicated; changed data merits fresh validation.
    seen=set()
    raw_identities={}
    from core.index_score_cache import raw_snapshot_identity,effective_index_identifier
    def raw_identity(commit):
        if commit not in raw_identities:
            raw_identities[commit]=raw_snapshot_identity(ROOT,commit)
        return raw_identities[commit]
    for path in list((STORE/"rounds").glob("*/plan.json")):
        p=load(path,{})
        if p.get("sourceCommit")==s["sourceCommit"]:
            seen.update(p.get("specs",{}))
            if effective is not None:
                effective.update(theory.effective_identifier(spec) for spec in p.get("specs",{}).values() if spec.get("grammar")==theory.VERSION)
            # A changed raw input warrants fresh index validation. Use tree
            # identity so unrelated checkpoint commits do not defeat dedup.
            previous_raw=p.get("rawCommit")
            if index_effective is not None and raw_commit and previous_raw:
                if previous_raw==raw_commit or raw_identity(previous_raw)==raw_identity(raw_commit):
                    index_effective.update(effective_index_identifier(spec) for spec in p.get("specs",{}).values() if spec.get("family")=="expanded")
    return seen

def elite_pools(s):
    """Shared research-only parent pools, selected across both generation methods."""
    from core.research_generation import temporal_profile, select_parents, select_nine_parents, prediction_key, better_exploration, PARENT_POOLS, policy_for_round, NINE_PARENT_VERSION
    generation_version=policy_for_round(s.get("round",0))
    nine=generation_version==NINE_PARENT_VERSION
    from core.index_score_cache import effective_model_config
    saved=load(STORE/"elite_pools.json",{}) or {}
    period_years=[y for y in s.get("years",[]) if research_year(y)] or list(DEV)
    same_period=saved.get("developmentYears",list(DEV))==period_years
    paths=[ROOT/r for r in prior_reports(s)]
    if nine or saved.get("version")!=4 or saved.get("generationPolicy")!=generation_version or not same_period:
        paths+=list((STORE/"rounds").glob("*/report.json"))
    if period_years==list(range(2020,2025)):
        from prepare_five_year_research import seed_for,SEED
        seed=seed_for(STORE,s,required=s.get("round")==196)
        if seed:paths.append(STORE/SEED)
    if nine:
        from core.parent_index import collect
        saved_entries=saved.get("pools",{}) if saved.get("version") in (2,3,4) and same_period else {}
        saved_exploration=saved.get("explorationBest",{}) if same_period and saved.get("generationPolicy")==generation_version else {}
        candidates,exploration=collect(ROOT,sorted(set(paths)),period_years,DEV,load,spec_id,saved_entries,saved_exploration)
        result={}
        for category,entries in candidates.items():
            identity=(lambda spec:sha(effective_model_config(spec["config"]))) if category=="index" else theory.effective_identifier
            result[category]=select_nine_parents(entries,identity,presorted=True)
        write(STORE/"elite_pools.json",{"version":4,"generationPolicy":generation_version,"developmentYears":period_years,"pools":result,"explorationBest":exploration})
        return result
    reports=[]
    for path in sorted(set(paths)):
        report=load(path,{}) or {}
        if report.get("developmentYears",list(DEV))==period_years:
            reports.append(report)
    pools={k:{} for k in PARENT_POOLS}
    # Separate research-only exploration record survives parent replacement.
    exploration={k:None for k in PARENT_POOLS}
    if same_period and saved.get("generationPolicy")==generation_version:
        for k,v in saved.get("explorationBest",{}).items():
            if k in exploration:exploration[k]=better_exploration(None,v)
    def retain(category,entry):
        spec=entry["spec"];score=entry["score"]
        if score is None or not math.isfinite(score) or not spec.get("family"):return
        expanded=spec.get("family")=="expanded"
        family="index" if expanded else "selection"
        if category and category not in (family,family+"-evolve",family+"-explore"):return
        source_category=category if category in (family+"-evolve",family+"-explore") else entry.get("category")
        if source_category not in (family+"-evolve",family+"-explore"):source_category=None
        category=family
        key=spec_id(spec);previous=pools[category].get(key)
        item={**entry,"id":key,"category":source_category}
        exploration[category]=better_exploration(exploration[category],item)
        if previous is None or score>previous["score"] or (score==previous["score"] and any(item.get(k) and not previous.get(k) for k in ("temporal","predictionKey","sample","category"))):
            pools[category][key]=item
    if saved.get("version") in (2,3,4) and same_period:
        for category,entries in saved.get("pools",{}).items():
            for entry in entries:retain(category,entry)
    for report in reports:
        snapshot=report.get("researchManifest",{}).get("historicalFingerprint")
        for record in ranked_for_research(report):
            retain(record.get("category"),{"spec":record["spec"],"score":research_score(record),
                   "temporal":temporal_profile(record,period_years),"snapshot":snapshot,"predictionKey":prediction_key(record,period_years),"sample":record.get("researchPredictionSample")})
        for probe in report.get("generationDiagnostics",{}).get("localEvidence",[]):
            for pool in pools.values():
                for key in (probe["parentId"],probe["childId"]):
                    if key in pool and snapshot and pool[key].get("snapshot")==snapshot:
                        item=pool[key]
                        # Keep the largest observed local sensitivity rather than
                        # repeatedly counting the same checkpoint on resume.
                        item["neighborGap"]=max(item.get("neighborGap",0.),abs(probe["scoreGap"]))
    result={}
    for category,entries in pools.items():
        identity=(lambda spec:sha(effective_model_config(spec["config"]))) if category.startswith("index") else theory.effective_identifier
        result[category]=select_nine_parents(list(entries.values()),identity) if nine else select_parents(list(entries.values()),identity,ELITE_LIMIT,exploration_best=exploration[category])
    write(STORE/"elite_pools.json",{"version":4,"generationPolicy":generation_version,"developmentYears":period_years,"pools":result,"explorationBest":exploration})
    return result

def plan(s):
    directory=round_dir(s); p=directory/"plan.json"
    existing=load(p)
    if existing:
        assert existing["sourceCommit"]==s["sourceCommit"]
        manifest=existing.get("researchManifest")
        if manifest:
            assert manifest["specFingerprint"]==sha(existing["specs"]), "Research plan specification changed"
            assert manifest["years"]==s["years"], "Research plan year scope changed"
            if "controlEventsFingerprint" in manifest:
                assert manifest["controlEventsFingerprint"]==sha(existing.get("controlEvents",{})), "Adopted comparison contract changed"
        return existing
    from promotion_gate import config,active_for,today
    cfg=config()
    controls={};control_events={}
    for event in (active_for(today(),cfg),*(e for e in cfg["events"] if e["effectiveDate"]>today())):
        spec=event.get("spec")
        if spec:
            controls[event["id"]]=spec
            if event.get("runtimeManifest"):control_events[event["id"]]=event
    pools=elite_pools(s)
    from core.research_generation import policy_for_round, NINE_PARENT_VERSION, selection_candidates, stagnation
    from core.policy import category_size, group_size, category_counts
    generation_version=policy_for_round(s["round"])
    size=category_size(s["round"])
    nine=generation_version==NINE_PARENT_VERSION
    recent=[load(STORE/"rounds"/str(n)/"report.json",{}) for n in range(max(1,s["round"]-8),s["round"])]
    stalls=stagnation([x for x in recent if x],RESEARCH_CATEGORIES,[y for y in s.get("years",DEV) if research_year(y)],s.get("historicalFingerprint"))
    effective_seen={theory.effective_identifier(spec) for spec in controls.values() if spec.get("grammar")==theory.VERSION}
    from core.index_score_cache import effective_index_identifier
    index_effective={effective_index_identifier(spec) for spec in controls.values() if spec.get("family")=="expanded"}
    raw_commit=s.get("researchManifest",{}).get("codeCommit") or head()
    seen=seen_specs(s,effective_seen,index_effective,raw_commit)|set(controls)
    unique={};categories={};origins={};lineages={}
    batches=[("selection-evolve","inherited",size,pools["selection"]),
             ("selection-explore","fresh",size,[])]
    for batch,(category,origin,target,parents) in enumerate(batches):
        seeds=[e["spec"] for e in parents]
        count=0
        targets=[(seed,target//len(seeds)+(pos<target%len(seeds))) for pos,seed in enumerate(seeds)] if nine and seeds else [(None,target)]
        for pos,(first_parent,quota) in enumerate(targets):
            end=count+quota
            for attempt in range(64):
                generated={}
                for spec in selection_candidates(s["round"],attempt,batch*32+pos if nine else batch,seeds,size,origin,generated,stalled=stalls[category]["stalled"],first_parent=first_parent):
                    key=spec_id(spec)
                    effective=theory.effective_identifier(spec)
                    if key in seen or key in unique or effective in effective_seen:continue
                    effective_seen.add(effective)
                    unique[key]=spec;categories[key]=category
                    lineages[key]=generated[key]
                    origins[key]=origin if seeds or origin=="fresh" else "bootstrap"
                    count+=1
                    if count==end:break
                if count==end:break
            if count!=end:raise RuntimeError("Unable to generate distinct "+category+" theories for parent quota")
    result={"version":VERSION,"sourceCommit":s["sourceCommit"],
            "round":s["round"],"specs":unique,"categories":categories,"origins":origins,"lineage":lineages,
            "generationPolicy":generation_version,"categorySize":size,"groupSize":group_size(s["round"]),"categoryCounts":category_counts(s["round"]),"stagnation":stalls,
            "parentEvidence":{spec_id(e["spec"]):{**{k:e.get(k) for k in ("score","snapshot","parentRole","temporal","category","parentSlot")},"parentPool":pool} for pool,entries in pools.items() for e in entries}}
    from integrated_research import add_candidates
    add_candidates(result,s,raw_commit,load,parents=pools,seen=seen,effective_seen=index_effective)
    assert len(result["specs"])==sum(result["categoryCounts"].values())
    assert all(list(categories.values()).count(k)==v for k,v in result["categoryCounts"].items())
    # The production comparator remains separate from the research count.
    if controls:
        result["controls"]=list(controls)
        result["specs"].update(controls)
        if control_events:result["controlEvents"]=control_events
    if s.get("researchManifest"):
        result["researchManifest"]={**s["researchManifest"],
            "liveFingerprint":s["fingerprint"],"historicalFingerprint":s["historicalFingerprint"],
            "years":list(s["years"]),"specFingerprint":sha(result["specs"]),
            "controlEventsFingerprint":sha(result.get("controlEvents",{}))}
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
    original=(r.get('modelMeta') or {}).get('labProduction') or {}
    if 'originalDanger' in original:pre['danger']=list(original['originalDanger'])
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

def choose(scored,danger,n,spec,*,joint_cache=None):
    if spec.get("grammar"):return theory.choose(scored,danger,n,spec,joint_cache=joint_cache)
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
    base=(meta.get("unifiedMain") or {}).get("basePrediction") or (meta.get("labProduction") or {}).get("originalPrediction") or r["prediction"]
    danger=(meta.get("labProduction") or {}).get("originalDanger",r.get("danger") or [])
    return 2+len(base["opponents"]),set(danger)

def walk_forward_scores(days,families,timing):
    """Yield prediction-date scores; training labels enter after a whole day."""
    training=[];model=Model(families);last_fit=-REFIT_DATES;count=0
    for i,d in enumerate(days):
        day=d["date"]
        if count>=MIN_TRAIN and i-last_fit>=REFIT_DATES:
            assert all(r["date"]<day for r in training)
            t=perf_counter()
            model=Model(families).fit(training)
            timing["fit"]+=perf_counter()-t
            last_fit=i
        pending=[]
        for r in d["races"]:
            if excluded(r):continue
            t=perf_counter()
            rows=features(day,r)
            timing["features"]+=perf_counter()-t
            t=perf_counter()
            scored=model.score(rows)
            timing["score"]+=perf_counter()-t
            yield {"date":day,"id":r["raceId"],"scores":scored}
            t=perf_counter()
            pending.extend(features(day,r,True))
            timing["features"]+=perf_counter()-t
        training.extend(pending);count+=len({r["race_id"] for r in pending})


def evaluate(s,p,year):
    from core.selection_score_cache import cache_directory, cache_key, load_scores, save_scores
    started=perf_counter()
    timing=defaultdict(float)
    specs={k:x for k,x in p["specs"].items() if x.get("family")!="expanded" and k not in p.get("controlEvents",{})}
    days=read_year(s["sourceCommit"],year)
    families=tuple(sorted({x["family"] for x in specs.values()}))
    races=[(d["date"],r) for d in days for r in d["races"] if not excluded(r)]
    expected=[(day,r["raceId"]) for day,r in races]
    runtime=p.get("researchManifest",{}).get("runtime")
    directory=cache_directory(ROOT)
    key=cache_key(days,year,families,runtime,MIN_TRAIN,REFIT_DATES) if runtime else None
    t=perf_counter()
    cached=load_scores(directory,key,expected,families) if key else None
    timing["cacheRead"]+=perf_counter()-t
    stream=iter(cached) if cached is not None else walk_forward_scores(days,families,timing)
    generated=[] if key and cached is None else None
    totals={k:old.bucket() for k in ("baseline",*specs)}
    fingerprints={k:PredictionFingerprint() for k in totals}
    from core.research_sample import sample_race,sample_pick
    from core.research_generation import generalization_enabled
    sample_enabled=generalization_enabled(p.get("generationPolicy")) and research_year(year)
    samples=defaultdict(list)
    monthly=defaultdict(lambda:{k:old.bucket() for k in totals})
    for (day,r),entry in zip(races,stream,strict=True):
        if (entry["date"],entry["id"])!=(day,r["raceId"]):
            raise ValueError("Score/race order mismatch")
        if generated is not None:generated.append(entry)
        result=r["result"];legacy.validate_result_payload(result,r["raceId"])
        scored=entry["scores"]
        n,danger=original_pool(r)
        t=perf_counter()
        joint_caches=defaultdict(dict)
        picks={"baseline":(r.get("modelMeta") or {}).get("labProduction",{}).get("originalPrediction") or r["prediction"],**{k:choose(scored[x["family"]],danger,n,x,joint_cache=joint_caches[x["family"]]) for k,x in specs.items()}}
        timing["selection"]+=perf_counter()-t
        t=perf_counter()
        sampled=sample_enabled and sample_race(r["raceId"])
        for k,pred in picks.items():
            if sampled:samples[k].append(sample_pick(pred))
            old.add_many(pred,result,totals[k],monthly[day[:7]][k])
            fingerprints[k].add(day,r["raceId"],pred)
        timing["settlement"]+=perf_counter()-t
    assert all(t["n"]==totals["baseline"]["n"] and t["winStake"]==totals["baseline"]["winStake"] for t in totals.values())
    out={"version":VERSION,"sourceCommit":s["sourceCommit"],"year":year,
         "raceCount":sum(len(d["races"]) for d in days),"totals":totals,"monthly":monthly,
         "predictionFingerprints":{k:v.value() for k,v in fingerprints.items()}}
    if sample_enabled:out["predictionSamples"]={k:"".join(v) for k,v in samples.items()}
    write(round_dir(s)/f"{year}.json",out)
    stored=False
    if generated is not None:
        t=perf_counter()
        stored=save_scores(directory,key,generated)
        timing["cacheWrite"]+=perf_counter()-t
    print("YEAR DONE",year,totals["baseline"]["n"],flush=True)
    print("RESEARCH PERFORMANCE",json.dumps({"round":s["round"],"year":year,"kind":"selection",
        "theories":len(specs),"races":totals["baseline"]["n"],"elapsedSeconds":round(perf_counter()-started,3),
        "scoreCache":"hit" if cached is not None else "stored" if stored else "miss",
        "phaseSeconds":{k:round(v,3) for k,v in timing.items()}},sort_keys=True),flush=True)

def stability_diagnostics(record,baseline_yearly,dev,check):
    """Descriptive annual variation only; no independent-holdout inference."""
    annual=record["yearly"]
    def period(years):
        rows=[annual[str(y)] for y in years]
        if not rows:return {"years":0}
        scores=[mean_roi(row) for row in rows]
        gaps=[mean_roi(annual[str(y)])-mean_roi(baseline_yearly[str(y)]) for y in years]
        return {"years":len(rows),"scoreMin":min(scores),"scoreMax":max(scores),
                "scoreRange":max(scores)-min(scores),
                "winRoiMin":min(row["winROI"] for row in rows),
                "triRoiMin":min(row["triROI"] for row in rows),
                "yearsBelowBaseline":sum(g<0 for g in gaps),
                "minBaselineGap":min(gaps)}
    return {"method":"annual-descriptive-v1","development":period(dev),"check":period(check),
            "developmentMinusCheck":mean_roi(record["development"])-mean_roi(record["check"]) if dev and check else None,
            "notIndependentHoldout":True}

def summarize(s,p):
    reports={y:load(round_dir(s)/f"{y}.json") for y in s["years"]}
    for y,d in reports.items():assert d["version"]==VERSION and d["sourceCommit"]==s["sourceCommit"]
    if any(x.get("family")=="expanded" for x in p["specs"].values()):
        from integrated_research import merge_results
        merge_results(s,p,reports,read_year,old,ROOT,round_dir(s))
    expanded_checkpoint=load(round_dir(s)/"expanded.json",{}) or {}
    expanded_evidence=expanded_checkpoint.get("predictionFingerprints",{})
    from core.adopted_controls import merge_controls
    merge_controls(ROOT,s,p,reports,read_year,old,round_dir(s),expanded_evidence)
    def agg(k,years):
        t=old.bucket()
        for y in years:
            for a,v in reports[y]["totals"][k].items():t[a]+=v
        return {**t,**old.ratios(t)}
    dev=[y for y in s["years"] if research_year(y)];check=[y for y in s["years"] if validation_year(y)]
    bd=agg("baseline",dev);bc=agg("baseline",check)
    records=[]
    for k,spec in p["specs"].items():
        a=agg(k,dev);b=agg(k,check)
        yearly={str(y):{**reports[y]["totals"][k],**old.ratios(reports[y]["totals"][k])} for y in s["years"]}
        # Rank only on the arithmetic mean of the two research-period ROIs.
        score=mean_roi(a)
        records.append({"id":k,"spec":spec,"category":p.get("categories",{}).get(k),"origin":p.get("origins",{}).get(k),"score":score,"development":a,"check":b,"yearly":yearly,
                        "gate":all(a[m]>=bd[m] and b[m]>=bc[m] for m in METRICS)})
        if spec.get("family")=="expanded":
            identities=expanded_evidence.get(k,{})
        else:
            identities={str(y):reports[y].get("predictionFingerprints",{}).get(k) for y in s["years"]}
        if set(identities)=={str(y) for y in s["years"]} and all(identities.values()):
            records[-1]["predictionFingerprints"]=identities
        elif p.get("researchManifest",{}).get("version",1)>=2:
            raise RuntimeError("Incomplete per-race prediction evidence: "+k)
        from core.research_generation import generalization_enabled
        if generalization_enabled(p.get("generationPolicy")):
            samples=expanded_checkpoint.get("predictionSamples",{}).get(k,{}) if spec.get("family")=="expanded" else {str(y):reports[y].get("predictionSamples",{}).get(k,"") for y in dev}
            if samples and all(samples.get(str(y)) for y in dev):
                records[-1]["researchPredictionSample"]={str(y):samples[str(y)] for y in dev}
    controls={r["id"]:r for r in records if r["id"] in p.get("controls",[])}
    records=[r for r in records if r["id"] not in controls]
    records.sort(key=lambda x:(-x["score"],x["id"]))
    champion=records[0]
    if not p.get("categories") and prior_reports(s):
        prior=load(ROOT/prior_reports(s)[-1])
        previous=best_for_research(prior)
        previous={**previous,"score":research_score(previous)}
        if previous["spec"].get("family")!="expanded" and prior["sourceCommit"]==s["sourceCommit"] and previous["score"]>champion["score"]:champion=previous
    report={"version":VERSION,"sourceCommit":s["sourceCommit"],"round":s["round"],
            **({"legacyPath":s["legacyPath"]} if s.get("legacyPath") else {}),
            "candidateCount":len(records),"developmentYears":dev,"checkYears":check,
            "baseline":{"development":bd,"check":bc},"champion":champion,
            "ranked":records,"controls":controls,"scorePolicy":"mean-roi-v1","notUnseenHoldout":True,"productionPromoted":False}
    # Diagnostics are calculated after ranking; no use in selection or adoption.
    if p.get("lineage"):
        report["lineage"]=p["lineage"]
    if p.get("generationPolicy"):
        from core.research_generation import temporal_profile,local_evidence
        report["generationDiagnostics"]={"policy":p["generationPolicy"],
            "championTemporal":temporal_profile(champion,dev),
            "stagnation":p.get("stagnation",{}),
            "localEvidence":local_evidence(p,records,p.get("researchManifest",{}).get("historicalFingerprint")),
            "researchOnly":True}
    baseline_yearly={str(y):old.ratios(reports[y]["totals"]["baseline"]) for y in s["years"]}
    report["diagnostics"]={"version":1,"notIndependentHoldout":True,
        "baselineYearly":baseline_yearly,
        "champion":stability_diagnostics(champion,baseline_yearly,dev,check),
        "candidateCount":len(records),
        "developmentPositiveCheckNegative":sum(mean_roi(r["development"])>mean_roi(bd) and mean_roi(r["check"])<mean_roi(bc) for r in records)}
    # Observational only, calculated after the champion is fixed.
    from core.research_stability import paired_month_variation
    if champion["spec"].get("family")!="expanded" and champion["id"] in p["specs"]:
        report["diagnostics"]["monthlySensitivity"]={
            "development":paired_month_variation(reports,champion["id"],dev),
            "check":paired_month_variation(reports,champion["id"],check)}
    else:
        report["diagnostics"]["monthlySensitivity"]={"available":False,"reason":"monthly-index-evidence-not-recorded"}
    if p.get("researchManifest"):
        report["researchManifest"]=p["researchManifest"]
        if p.get("rawCommit"):report["rawCommit"]=p["rawCommit"]
    path=round_dir(s)/"report.json";write(path,report)
    s["reports"]=(s.get("reports",[])+[str(path.relative_to(ROOT))])[-2:]
    finished=s["round"];s["round"]+=1;s.pop("legacyPath",None)
    write(STORE/"latest.json",report);write(STATE,s)
    print("ROUND DONE",finished,"champion",champion["id"],"gate",champion["gate"],flush=True)

def run():
    s=state()
    from research_maintenance import paused
    if paused(s,ROOT):
        print("RESEARCH MAINTENANCE HOLD: next round",s["round"],flush=True)
        return
    if s["round"]>=201:
        print("Legacy research ended at R200; use renewal-operational.yml",flush=True)
        return
    days=live_data()
    s=prepare_round(s,days)
    existing=load(round_dir(s)/"plan.json")
    if existing:verify_frozen_plan(existing,ROOT)
    write(STATE,s)
    # Adoption uses completed historical research and validation only.
    from promotion_gate import tick
    tick(days)
    p=plan(s);verify_frozen_plan(p,ROOT);directory=round_dir(s)
    year=next((y for y in s["years"] if not (directory/f"{y}.json").exists()),None)
    if year is not None:evaluate(s,p,year)
    else:
        if p.get("researchMode")=="integrated-v3":
            from integrated_research import advance_expanded
            if not advance_expanded(s,p,read_year,ROOT,directory,max_groups=1):return
        summarize(s,p)
        tick(days)

def active():
    from research_maintenance import paused
    s=state()
    return s["round"]<201 and not paused(s,ROOT)

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--active",action="store_true");p.add_argument("--adoption-only","--shadow-only",dest="adoption_only",action="store_true")
    a=p.parse_args()
    if a.active:print("true" if active() else "false")
    elif a.adoption_only:
        if active():
            from promotion_gate import tick
            tick(live_data())
        else:print("RESEARCH MAINTENANCE HOLD: adoption-only skipped",flush=True)
    else:run()
