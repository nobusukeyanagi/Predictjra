"""Independent renewal inference adapter for eventual publication.

No state or production writes. Replay uses the same chronological scoring
and pure selection function as research, without reading cached predictions.
Live scoring handles only completed prior dates; target outcomes are removed.
"""
from collections import defaultdict
from copy import deepcopy
from .renewal_generation import structure,score_families
from .renewal_worker import predict_rules

def clean(r):
    r=deepcopy(r)
    for key in ("result","winOdds","winReturn","payout","status","stake","winStake"):
        r.pop(key,None)
    (r.get("modelMeta") or {}).pop("nonStarters",None)
    return r

def replay(model,rule,days,read_day=None):
    import continuous_lab as lab
    import raw_racing_research as raw
    days=sorted(days,key=lambda d:d["date"])
    if len({d["date"] for d in days})!=len(days):raise ValueError("duplicate date")
    picks={}
    def store(day,r,entry,hs=None):
        rid=r["raceId"]
        if rid in picks or (day,rid)!=(entry["date"],entry["id"]):raise ValueError("replay race mismatch")
        picks[rid]=deepcopy(predict_rules(model,[rule],day,r,entry,hs)[0])
    if structure(model)["family"]=="expanded":
        if read_day is None:raise ValueError("missing frozen raw history")
        pending={d["date"] for d in days if not lab.complete_day(d)}
        mapping={d["date"]:[clean(r) for r in d["races"]] if d["date"] in pending else d["races"] for d in days}
        stream=raw.walk_forward_index_scores(model["spec"]["config"],mapping,read_day,pending_days=pending)
        for (day,r,hs),entry in zip(raw.eligible_races(mapping),stream,strict=True):
            if entry["horses"]!=[int(h["no"]) for h in hs]:raise ValueError("replay runner mismatch")
            store(day,r,entry,hs)
    else:
        from promotion_gate import fitted_model
        families=score_families(model)
        for year in sorted({d["date"][:4] for d in days}):
            annual=[d for d in days if d["date"][:4]==year]
            # Exact annual schedule for settled days; incomplete target dates
            # do not advance training or expose labels.
            if all(lab.complete_day(d) for d in annual):
                expected=((d["date"],r) for d in annual for r in d["races"] if not lab.excluded(r))
                for (day,r),entry in zip(expected,lab.walk_forward_scores(annual,families,defaultdict(float)),strict=True):
                    store(day,r,entry)
            else:
                prior=[]
                for d in annual:
                    day=d["date"];scorer=fitted_model(prior,day,families)
                    for r in d["races"]:
                        if lab.excluded(r):continue
                        r=clean(r)
                        entry={"date":day,"id":r["raceId"],"scores":scorer.score(lab.features(day,r))}
                        store(day,r,entry)
                    if lab.complete_day(d):prior.append(d)
    expected={r["raceId"] for d in days for r in d["races"] if not lab.excluded(r)}
    if set(picks)!=expected:raise ValueError("incomplete replay")
    return picks

def live_scorer(model,rule,prior_days,day,read_day=None):
    import continuous_lab as lab
    import raw_racing_research as raw
    if any(d["date"]>=day or not lab.complete_day(d) for d in prior_days):
        raise ValueError("live prior must be earlier completed dates")
    if structure(model)["family"]=="expanded":
        if read_day is None:raise ValueError("missing raw history")
        captured=[]
        days={d["date"]:d["races"] for d in sorted(prior_days,key=lambda d:d["date"])}
        for _ in raw.walk_forward_index_scores(model["spec"]["config"],{**days,day:[]},read_day,target_day=day,capture_target=captured.append):pass
        if len(captured)!=1:raise ValueError("missing trained context")
        def choose(r):
            r=clean(r);hs,entry=captured[0](r)
            return deepcopy(predict_rules(model,[rule],day,r,entry,hs)[0])
    else:
        from promotion_gate import fitted_model
        scorer=fitted_model(prior_days,day,score_families(model))
        def choose(r):
            r=clean(r)
            entry={"date":day,"id":r["raceId"],"scores":scorer.score(lab.features(day,r))}
            return deepcopy(predict_rules(model,[rule],day,r,entry)[0])
    return choose

def _replay_annual(model,rule,annual):
    return replay(model,rule,annual)

def parallel_replay(model,rule,days,read_day=None):
    """Independently recompute annual selection scores without sharing predictions.

    Expanded models train across years; they must retain their serial chronology.
    Keep two numerical threads per process; never split the same year's training.
    """
    import os
    from concurrent.futures import ProcessPoolExecutor
    from concurrent.futures.process import BrokenProcessPool
    from multiprocessing import get_context
    import continuous_lab as lab
    annual={}
    for d in sorted(days,key=lambda d:d["date"]):
        annual.setdefault(d["date"][:4],[]).append(d)
    if (structure(model)["family"]=="expanded" or len(annual)<2 or
        (os.cpu_count() or 1)<4 or
        any(not lab.complete_day(d) for d in days) or
        len({d["date"] for d in days})!=len(days)):
        return replay(model,rule,days,read_day)
    try:
        with ProcessPoolExecutor(max_workers=2,mp_context=get_context("spawn")) as pool:
            futures=[pool.submit(_replay_annual,model,rule,ds) for ds in annual.values()]
            result={}
            for f in futures:
                picks=f.result()
                if result.keys() & picks.keys():raise ValueError("duplicate annual replay race")
                result.update(picks)
    except (OSError,BrokenProcessPool) as exc:
        print("PARALLEL REPLAY unavailable; independent serial fallback",type(exc).__name__,flush=True)
        return replay(model,rule,days,read_day)
    expected={r["raceId"] for d in days for r in d["races"] if not lab.excluded(r)}
    if set(result)!=expected:raise ValueError("incomplete parallel replay")
    print("PARALLEL REPLAY",len(annual),"annual jobs",len(result),"races",flush=True)
    return result

def verify_replay(model,rule,days,expected,read_day=None,*,parallel=False):
    import continuous_lab as lab
    import logic_lab as old
    from .prediction_fingerprint import PredictionFingerprint
    from .renewal_generation import theory_id
    if expected["id"]!=theory_id(model,rule):raise ValueError("theory mismatch")
    picks=(parallel_replay if parallel else replay)(model,rule,days,read_day)
    evidence={};coverage={};totals={}
    for d in sorted(days,key=lambda d:d["date"]):
        day=d["date"];y=day[:4]
        t=totals.setdefault(y,old.bucket());fp=evidence.setdefault(y,PredictionFingerprint())
        for r in d["races"]:
            if lab.excluded(r):continue
            rid=r["raceId"];p=picks[rid];ids=coverage.setdefault(y,[]);i=len(ids)
            if str(rid)!=expected["coverage"][y][i] or [*p["axes"],*p["opponents"]]!=expected["predictions"][y][i]:
                raise ValueError("research/replay prediction mismatch "+str(rid)
                    +" model="+str(model.get("modelId"))+" algorithm="+str(model.get("spec",{}).get("config",{}).get("algorithm","histogram/default"))
                    +" theory="+expected["id"]+" expected="+str(expected["predictions"][y][i])
                    +" replay="+str([*p["axes"],*p["opponents"]]))
            ids.append(str(rid));old.add(t,p,r["result"]);fp.add(day,rid,p)
    if coverage!=expected["coverage"] or totals!=expected["yearly"]:
        raise ValueError("research/replay coverage or settlement mismatch")
    return {"id":expected["id"],"yearly":totals,"predictionFingerprints":{y:f.value() for y,f in evidence.items()},
            "exactPicksVerified":sum(map(len,coverage.values()))}
