"""Non-publishing index inference for pre-race parity validation.

This path does not register an adoption or modify any race, source, or result.
"""
from copy import deepcopy
from datetime import date
import raw_racing_research as raw
from settlement_rules import main_horse


def predict_day(spec, prior_days, target_day, races, read_day):
    date.fromisoformat(target_day)
    if list(prior_days)!=sorted(prior_days) or any(day>=target_day for day in prior_days):
        raise ValueError("Only earlier completed days may train the index model")
    for day, rows in prior_days.items():
        if not rows or any(not r.get("result") for r in rows):
            raise ValueError("Incomplete prior day: "+day)
    # Strip target outcomes explicitly; retain only the exact inputs used by
    # the historical index feature pipeline, including original legacy picks.
    targets=[]
    for race in races:
        r=deepcopy(race)
        for field in ("result","winOdds","winReturn","payout","status","stake","winStake"):
            r.pop(field,None)
        (r.get("modelMeta") or {}).pop("nonStarters",None)
        targets.append(r)
    days={**prior_days,target_day:targets}
    expected=list(raw.eligible_races({target_day:targets}))
    if len(expected)!=sum(not raw.old.excluded(r) for r in targets):
        raise ValueError("Missing target prediction or index inputs")
    if len({r["raceId"] for _,r,_ in expected})!=len(expected):
        raise ValueError("Duplicate target race")
    entries=(e for e in raw.walk_forward_index_scores(spec["config"],days,read_day,target_day=target_day) if e["date"]==target_day)
    out={}
    for (_,race,hs),entry in zip(expected,entries,strict=True):
        if entry["id"]!=race["raceId"]:raise ValueError("Target score identity mismatch")
        pick=raw.prediction_from_score(race,hs,entry,spec["policy"])
        main_horse(pick)
        if not set(pick["axes"]+pick["opponents"])<={int(h["no"]) for h in hs}:
            raise ValueError("Unknown target horse")
        out[race["raceId"]]=deepcopy(pick)
    return out


def replay_completed(spec, days, read_day):
    """Reconstruct the full chronological research period, not each year alone.

    Never publish. Require exact coverage of all non-disabled races and
    strictly increasing completed dates. Return a new prediction mapping.
    """
    if list(days)!=sorted(days):
        raise ValueError("Replay dates must be chronological")
    for day,races in days.items():
        date.fromisoformat(day)
        if not races or any(not r.get("result") for r in races):
            raise ValueError("Incomplete replay date: "+day)
    expected=list(raw.eligible_races(days))
    if len(expected)!=sum(not raw.old.excluded(r) for races in days.values() for r in races):
        raise ValueError("Incomplete index coverage")
    out={}
    stream=raw.walk_forward_index_scores(spec["config"],days,read_day)
    for (day,race,hs),entry in zip(expected,stream,strict=True):
        rid=race["raceId"]
        if (entry["date"],entry["id"],entry["horses"])!=(day,rid,[int(h["no"]) for h in hs]) or rid in out:
            raise ValueError("Replay identity mismatch")
        pick=raw.prediction_from_score(race,hs,entry,spec["policy"])
        main_horse(pick)
        if not set(pick["axes"]+pick["opponents"])<={int(h["no"]) for h in hs}:
            raise ValueError("Unknown replay horse")
        out[rid]=deepcopy(pick)
    return out


def replay_projection(spec, dated_days, read_day):
    """One chronological pass for a public-format history incl. pending days.

    No publication or event writes. Incomplete days never enter training or
    the raw-result history and do not advance the completed-day refit clock.
    """
    from continuous_lab import complete_day
    days={}
    pending=set()
    for entry in sorted(dated_days,key=lambda d:d["date"]):
        day=entry["date"]
        date.fromisoformat(day)
        if day in days:raise ValueError("Duplicate projection date")
        races=entry["races"]
        if not races:continue
        if not complete_day(entry):
            pending.add(day)
            races=deepcopy(races)
            for r in races:
                for field in ("result","winOdds","winReturn","payout","status","stake","winStake"):
                    r.pop(field,None)
                (r.get("modelMeta") or {}).pop("nonStarters",None)
        days[day]=races
    expected=list(raw.eligible_races(days))
    if len(expected)!=sum(not raw.old.excluded(r) for races in days.values() for r in races):
        raise ValueError("Incomplete projection coverage")
    stream=raw.walk_forward_index_scores(spec["config"],days,read_day,pending_days=pending)
    picks={}
    for (day,race,hs),score in zip(expected,stream,strict=True):
        rid=race["raceId"]
        if (score["date"],score["id"],score["horses"])!=(day,rid,[int(h["no"]) for h in hs]) or rid in picks:
            raise ValueError("Projection identity mismatch")
        p=raw.prediction_from_score(race,hs,score,spec["policy"])
        main_horse(p)
        if not set(p["axes"]+p["opponents"])<={int(h["no"]) for h in hs}:raise ValueError("Unknown projection horse")
        picks[rid]=deepcopy(p)
    return picks


def prepare_live_scorer(spec, prior_days, target_day, read_day):
    """Fit the chronological context once and reuse it for target race cards."""
    from continuous_lab import complete_day
    from threadpoolctl import threadpool_limits
    date.fromisoformat(target_day)
    if list(prior_days)!=sorted(prior_days) or any(day>=target_day for day in prior_days):
        raise ValueError("Only earlier completed dates may train")
    if any(not complete_day({"date":day,"races":races}) for day,races in prior_days.items()):
        raise ValueError("Incomplete training date")
    captured=[]
    with threadpool_limits(limits=2):
        for _ in raw.walk_forward_index_scores(spec["config"],{**prior_days,target_day:[]},read_day,
                                               target_day=target_day,capture_target=captured.append):
            pass
    if len(captured)!=1:raise RuntimeError("Missing prepared index context")
    score=captured[0]
    def predict(race):
        r=deepcopy(race)
        for field in ("result","winOdds","winReturn","payout","status","stake","winStake"):
            r.pop(field,None)
        (r.get("modelMeta") or {}).pop("nonStarters",None)
        with threadpool_limits(limits=2):
            hs,entry=score(r)
            pick=raw.prediction_from_score(r,hs,entry,spec["policy"])
        main_horse(pick)
        if not set(pick["axes"]+pick["opponents"])<={int(h["no"]) for h in hs}:
            raise ValueError("Unknown live horse")
        return deepcopy(pick)
    return predict
