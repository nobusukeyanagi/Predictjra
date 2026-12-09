"""One selection for the displayed main, win ticket and trifecta first axis.

The existing D3 win selector runs on pre-race indices only. Preserve the
selected horse set, danger horse, and second axis whenever possible.
"""
from __future__ import annotations
from copy import deepcopy
import settlement_rules as settlement
from single_win_runtime import RollingRebuildSingleWin, build_live_context, decide_live_race

VERSION = "unified-d3-main-v1"


def promote(prediction, main):
    p = deepcopy(prediction)
    original_main = settlement.main_horse(p)
    axes = [int(x) for x in p["axes"]]
    opponents = [int(x) for x in p["opponents"]]
    main = int(main)
    if main == axes[0]:
        return p
    if main == axes[1]:
        p["axes"] = [main, original_main]
    elif main in opponents:
        p["axes"] = [main, axes[1]]
        p["opponents"] = [original_main if x == main else x for x in opponents]
    else:
        raise ValueError("Win selector returned a horse outside the selected set")
    settlement.main_horse(p)
    return p


def applied(race):
    return ((race.get("modelMeta") or {}).get("unifiedMain") or {}).get("version") == VERSION


def pre_race(race):
    # Do not pass the target result, payouts, or post-race nonstarter flags to D3.
    meta = race.get("modelMeta") or {}
    base = (meta.get("unifiedMain") or {}).get("basePrediction") or race["prediction"]
    return {"raceId": race["raceId"], "raceNo": race.get("raceNo"),
            "horseCount": race.get("horseCount"), "prediction": deepcopy(base),
            "danger": list(race.get("danger") or []), "predictionDisabled": False,
            "modelMeta": {"indexDetail": deepcopy(meta.get("indexDetail") or {})}}


def fallback(pre):
    main = settlement.main_horse(pre["prediction"])
    meta = settlement.single_metadata(pre["prediction"])
    meta.update(modelMode="base-single-ev-fallback", action="published-main")
    return main, meta, []


def apply_choice(race, main, payload, *, retrospective=False):
    if applied(race):
        return race
    base = deepcopy(race["prediction"])
    new = promote(base, main)
    meta = race.setdefault("modelMeta", {})
    record = {"version": VERSION, "basePrediction": base,
              "main": int(main), "retrospective": bool(retrospective)}
    if retrospective and race.get("result"):
        record["previousSettlement"] = {k: race.get(k) for k in
            ("winMain", "winReturn", "payout", "stake", "status", "winStake")}
        if new != base:
            race["historicalReconstruction"] = True
    meta["unifiedMain"] = record
    meta["singleWin"] = payload
    detail = meta.get("indexDetail")
    if detail:
        detail["prediction"] = {**deepcopy(new), "excluded": list(race.get("danger") or new.get("excluded") or [])}
    race["prediction"] = new
    settlement.normalize(race)
    return race


def rolling_decision(selector, day, race):
    pre = pre_race(race)
    if not pre["modelMeta"]["indexDetail"].get("horses"):
        return fallback(pre)
    return selector.decide(day, pre)


def live_context(data, day):
    # Use only prior finalized races in the current season, matching annual
    # walk-forward replay. No same-day results or target-market inputs.
    season = str(day)[:4]
    history = {"days": [d for d in data.get("days", [])
                        if str(d.get("date", "")).startswith(season)]}
    return build_live_context(history, day)


def apply_live(race, day, context):
    if applied(race):
        return race
    pre = pre_race(race)
    if not pre["modelMeta"]["indexDetail"].get("horses"):
        main, payload, _ = fallback(pre)
    else:
        main, payload = decide_live_race(day, pre, context)
    return apply_choice(race, main, payload)
