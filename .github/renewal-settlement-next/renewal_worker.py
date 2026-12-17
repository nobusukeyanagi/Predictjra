"""Renewal model worker: one chronological score stream, multiple rules.

Read-only with respect to canonical research, production and adoption. Cache
keys are fail-closed: exact model, rule, inputs, code/runtime, ordered coverage.
The result cache is per theory; changed rules need not invalidate horse scores.
"""
from collections import defaultdict
from pathlib import Path
from time import perf_counter
import gzip
import json
import numpy as np
from .renewal_generation import model_id,theory_id,score_families,selection_scores,structure
from .renewal_layout import fingerprint,RESEARCH_YEARS
from .renewal_rules import evaluate_portable,selection_inputs,index_inputs
from .selection_score_cache import digest,canonical
from .json_io import atomic_write_bytes
from .renewal_envelope import read_envelope,write_envelope
from .renewal_review import verify_inputs

VERSION="renewal-worker-v1"
MAX_RAW=64*1024*1024

def prepare_prediction(model,day,race,entry,hs=None):
    """Prepare one immutable prediction-time context for repeated rules."""

    import continuous_lab as lab
    import raw_racing_research as raw
    from settlement_rules import main_horse
    n,danger=lab.original_pool(race)
    expanded=structure(model)["family"]=="expanded"
    if expanded:
        if entry["probabilities"] is None:
            fallback=lab.Model(("index",)).score(lab.features(day,race))["index"]
            by={int(r["horse_number"]):r for r in fallback}
            if set(by)!={int(h["no"]) for h in hs}:raise ValueError("cold start horse mismatch")
            names,w,p,m=selection_inputs([by[int(h["no"])] for h in hs])
        else:names,w,p,m=index_inputs(hs,entry)
        scored=None
    else:
        scored=selection_scores(model,entry["scores"])
        names,w,p,m=selection_inputs(scored)
    original=(race.get("modelMeta") or {}).get("labProduction",{}).get("originalPrediction") or race["prediction"]
    return {"day":day,"race":race,"entry":entry,"hs":hs,"expanded":expanded,
            "scored":scored,"names":names,"w":w,"p":p,"m":m,"original":original,"danger":danger,"n":n}

def predict_rules(model,rules,day,race,entry,hs=None,capture=None):
    """Only score vectors and prediction-time metadata enter selection."""
    return predict_prepared(prepare_prediction(model,day,race,entry,hs),rules,capture=capture)

def predict_prepared(context,rules,capture=None):
    import continuous_lab as lab
    import raw_racing_research as raw
    from settlement_rules import main_horse
    day,race,entry,hs,expanded,scored,names,w,p,m,original,danger,n=(
        context[k] for k in ("day","race","entry","hs","expanded","scored","names","w","p","m","original","danger","n"))
    if capture is not None:
        capture([str(race["raceId"]),[int(x) for x in names],*[list(map(float,v)) for v in (w,p,m)],min(n-2,len(names)-2)])
    portable=[(i,r) for i,r in enumerate(rules) if "kind" not in r]
    output=[None]*len(rules)
    if portable:
        picks=evaluate_portable(names,w,p,m,min(n-2,len(names)-2),[r for _,r in portable])
        for (i,_),pick in zip(portable,picks,strict=True):output[i]=pick
    # V2 rules are explicitly versioned: old unwrapped rules keep the old
    # native dispatch and historical identities.
    from .renewal_shared_v2 import evaluate_shared
    from .renewal_legacy_rules import KIND, predict as predict_legacy, proxy_selection_rows
    shared=[(i,r) for i,r in enumerate(rules) if r.get("kind")=="shared-v2"]
    if shared:
        picks=evaluate_shared(names,w,p,m,min(n-2,len(names)-2),[r for _,r in shared])
        for (i,_),pick in zip(shared,picks,strict=True):output[i]=pick
    joint={}
    if expanded and any(r.get("kind")==KIND and r["legacy"]["kind"]=="selection" for r in rules):
        # Reuse proxy features for repeated evaluations of this race, not
        # across models or races. The returned prediction is unchanged.
        if "proxyScored" not in context:
            context["proxyScored"]=proxy_selection_rows(day,race,names,w,p,m)
        scored=context["proxyScored"]
    for i,r in enumerate(rules):
        if r.get("kind")=="shared-v2":continue
        if r.get("kind")==KIND:
            output[i]=predict_legacy(r,expanded=expanded,entry=entry,day=day,race=race,hs=hs,scored=scored,
                names=names,w=w,p=p,m=m,original=original,danger=danger,n=n,joint_cache=joint)
        elif r.get("kind")=="selection" and not expanded:
            output[i]=lab.choose(scored,danger,n,r["spec"],joint_cache=joint)
        elif r.get("kind")=="index-policy" and expanded:
            # Keep old rule behavior at cold start; portable rules instead
            # use the explicitly documented pre-race fallback.
            output[i]=original if entry["probabilities"] is None else raw.select(hs,np.asarray(w),np.asarray(p),np.asarray(m),original,r["policy"])
        elif "kind" in r:raise ValueError("rule is incompatible with score model")
    for pick in output:
        main_horse(pick)
        if not set(pick["axes"]+pick["opponents"])<=set(names):raise ValueError("prediction contains unknown runner")
    return output

def result_key(model,rule,snapshot):
    return fingerprint({"version":VERSION,"model":model_id(model),"theory":theory_id(model,rule),"snapshot":snapshot})

def load_result(path,key,coverage):
    try:
        if path.stat().st_size>MAX_RAW:return None
        with gzip.open(path,"rb") as f:raw=f.read(MAX_RAW+1)
        if len(raw)>MAX_RAW:return None
        w=json.loads(raw);p=w["payload"]
        if w["key"]!=key or w["digest"]!=digest(p) or p["coverage"]!=coverage:return None
        if set(p["yearly"])!=set(coverage) or set(p["predictions"])!=set(coverage):return None
        for year,ids in coverage.items():
            rows=p["predictions"][year]
            if p["yearly"][year]["n"]!=len(ids) or len(rows)!=len(ids) or any(len(r)<3 or len(set(r))!=len(r) for r in rows):return None
        return p
    except (OSError,EOFError,ValueError,TypeError,KeyError,AttributeError):return None

def save_result(path,key,p):
    raw=canonical({"key":key,"digest":digest(p),"payload":p})
    if len(raw)>MAX_RAW:raise ValueError("oversized theory evidence")
    atomic_write_bytes(path,gzip.compress(raw,compresslevel=3,mtime=0))

def settle_rule_picks(picks,result,buckets):
    """Reuse identical ordered axis/opponent settlement within one race only."""
    import logic_lab as old
    grouped={}
    for pick,bucket in zip(picks,buckets,strict=True):
        key=(tuple(pick["axes"]),tuple(pick["opponents"]))
        if key not in grouped:grouped[key]=(pick,[])
        grouped[key][1].append(bucket)
    for pick,targets in grouped.values():
        old.add_many(pick,result,*targets)

def evaluate_model(model,theories,*,source_commit,raw_commit,years,root,cache,review=False,score_capture=None):
    import continuous_lab as lab
    import logic_lab as old
    import raw_racing_research as raw
    import update_races as legacy
    from .research_runtime import identity
    from .frozen_raw_days import reader
    from . import index_score_cache as ix
    from . import selection_score_cache as sx
    started=perf_counter()
    years=tuple(years)
    if years!=tuple(sorted(set(years))) or tuple(y for y in years if y<2025)!=RESEARCH_YEARS:
        raise ValueError("fixed chronological five-year research required")
    if len({t["id"] for t in theories})!=len(theories) or (not theories and score_capture is None):raise ValueError("duplicate or empty theory list")
    if any(t["id"]!=theory_id(model,t["policy"]) for t in theories):raise ValueError("wrong theory identity")
    days={str(y):lab.read_year(source_commit,y) for y in years}
    expanded=structure(model)["family"]=="expanded"
    all_days={d["date"]:d["races"] for ds in days.values() for d in ds}
    expected={str(y):[(d["date"],r) for d in days[str(y)] for r in d["races"] if not lab.excluded(r)] for y in years}
    coverage={y:[str(r["raceId"]) for _,r in rs] for y,rs in expected.items()}
    if any(not ids or len(ids)!=len(set(ids)) for ids in coverage.values()):raise ValueError("invalid race coverage")
    if expanded:
        races=list(raw.eligible_races(all_days))
        if [(day,str(r["raceId"])) for day,r,_ in races]!=[(day,str(r["raceId"])) for rs in expected.values() for day,r in rs]:
            raise ValueError("expanded/selection race coverage differs")
    runtime=identity(root)
    raw_id=ix.raw_snapshot_identity(root,raw_commit,include_grades=True)
    snapshot=fingerprint({"data":digest(days),"raw":raw_id,"runtime":runtime,"years":years,"version":VERSION})
    # Exact per-theory checkpoints. Only missing rules are re-evaluated.
    results={};pending=[]
    for t in theories:
        key=result_key(model,t["policy"],snapshot)
        path=cache/"results"/(key+".json.gz")
        cached=load_result(path,key,coverage)
        if cached and cached["id"]==t["id"] and cached["snapshot"]==snapshot:results[t["id"]]=cached
        else:pending.append((t,key,path))
    review_inputs=None;capture_review=False
    if review:
        review_path=cache/"review-inputs"/(fingerprint({"model":model_id(model),"snapshot":snapshot})+".json.gz")
        try:
            review_inputs=read_envelope(review_path)
            verify_inputs(review_inputs,coverage)
        except (OSError,EOFError,ValueError,TypeError,KeyError):
            review_inputs={str(y):[] for y in RESEARCH_YEARS};capture_review=True
    print("RENEWAL CACHE",len(results),"hits",len(pending),"misses",flush=True)
    if pending or capture_review or score_capture is not None:
        policies=[t["policy"] for t,_,_ in pending]
        for t,_,_ in pending:
            results[t["id"]]={"id":t["id"],"snapshot":snapshot,"coverage":coverage,
                 "yearly":{y:old.bucket() for y in coverage},"predictions":{y:[] for y in coverage}}
        def settle(day,r,entry,hs=None):
            if (day,r["raceId"])!=(entry["date"],entry["id"]):raise ValueError("score/race identity mismatch")
            legacy.validate_result_payload(r["result"],r["raceId"])
            capture=review_inputs[day[:4]].append if capture_review and day[:4] in review_inputs else None
            if score_capture is not None:score_capture(day,r,entry,hs)
            if not pending and capture is None:return
            picks=predict_rules(model,policies,day,r,entry,hs,capture=capture)
            y=day[:4]
            buckets=[results[t["id"]]["yearly"][y] for t,_,_ in pending]
            settle_rule_picks(picks,r["result"],buckets)
            for (t,_,_),pick in zip(pending,picks,strict=True):
                results[t["id"]]["predictions"][y].append([*pick["axes"],*pick["opponents"]])
        if expanded:
            config=model["spec"]["config"]
            exp=[(day,r["raceId"],[int(h["no"]) for h in hs]) for day,r,hs in races]
            key=ix.cache_key(all_days,config,raw_id,runtime,raw.MIN_TRAIN_ROWS)
            score_dir=cache/"index-scores"
            stored=ix.load_scores(score_dir,key,exp)
            generated=[] if stored is None else None
            stream=iter(stored) if stored is not None else raw.walk_forward_index_scores(config,all_days,reader(root,raw_commit))
            for (day,r,hs),entry in zip(races,stream,strict=True):
                if entry["horses"]!=[int(h["no"]) for h in hs]:raise ValueError("runner mismatch")
                if generated is not None:generated.append(entry)
                settle(day,r,entry,hs)
            if generated is not None:ix.save_scores(score_dir,key,generated,exp)
        else:
            families=score_families(model)
            for y,rs in expected.items():
                exp=[(day,r["raceId"]) for day,r in rs]
                key=sx.cache_key(days[y],int(y),families,runtime,lab.MIN_TRAIN,lab.REFIT_DATES)
                score_dir=cache/"selection-scores"
                stored=sx.load_scores(score_dir,key,exp,families)
                generated=[] if stored is None else None
                stream=iter(stored) if stored is not None else lab.walk_forward_scores(days[y],families,defaultdict(float))
                for (day,r),entry in zip(rs,stream,strict=True):
                    if generated is not None:generated.append(entry)
                    settle(day,r,entry)
                if generated is not None:sx.save_scores(score_dir,key,generated)
        for t,key,path in pending:
            p=results[t["id"]]
            if any(p["yearly"][y]["n"]!=len(ids) or len(p["predictions"][y])!=len(ids) for y,ids in coverage.items()):
                raise ValueError("incomplete theory evidence")
            save_result(path,key,p)
    if capture_review:
        verify_inputs(review_inputs,coverage)
        write_envelope(review_path,review_inputs)
    print("RENEWAL MODEL DONE",model_id(model),len(theories),"races",sum(map(len,coverage.values())),"seconds",round(perf_counter()-started,2),flush=True)
    return {"version":VERSION,"modelId":model_id(model),"snapshot":snapshot,"coverage":coverage,
            "sourceCommit":source_commit,"rawCommit":raw_commit,"runtime":runtime,"records":results,
            **({"reviewInputs":review_inputs} if review else {})}
