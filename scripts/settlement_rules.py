"""Single source of truth for the published betting contract.

Single win = first displayed axis only. Trifecta = both axes and one
opponent in any order. Sum all covered official combinations (dead heats).
No model or outcome-derived selection is permitted here.
"""
from __future__ import annotations

from core.post_settlement import settlement_places

VERSION = "published-main-v1"


def main_horse(prediction):
    axes = [int(x) for x in prediction.get("axes", [])]
    opponents = [int(x) for x in prediction.get("opponents", [])]
    if len(axes) != 2 or len(set(axes)) != 2 or not opponents or len(set(opponents)) != len(opponents) or set(axes) & set(opponents):
        raise ValueError("Invalid two-axis prediction")
    return axes[0]


def covered(prediction, combo):
    axes = [int(x) for x in prediction.get("axes", [])]
    opponents = set(int(x) for x in prediction.get("opponents", []))
    horses = [int(x) for x in combo]
    return (len(axes) == 2 and len(set(axes)) == 2 and not (set(axes) & opponents)
            and len(horses) == 3 and len(set(horses)) == 3
            and set(axes).issubset(horses) and len(opponents & set(horses)) == 1)


def single_metadata(prediction):
    main = main_horse(prediction)
    return {"version": VERSION, "main": main, "action": "published-main",
            "actionMains": {"published-main": main}, "modelMode": "fixed-first-axis"}


def amounts(prediction, result):
    main = main_horse(prediction)
    winners = {int(x) for x in settlement_places(result)[0]}
    win = sum(int(x["payout"]) for x in result["winPayouts"]
              if main in winners and main in [int(n) for n in x["horses"]])
    tri = sum(int(x["payout"]) for x in result["trifectas"] if covered(prediction, x["horses"]))
    return main, win, tri


def fields(prediction, result=None):
    main = main_horse(prediction)
    out = {"winMain": main, "winStake": 100, "stake": 600 * len(prediction["opponents"])}
    if result:
        _, win, tri = amounts(prediction, result)
        out.update(winReturn=win, payout=tri, status="hit" if tri else "miss")
    else:
        out.update(winReturn=0, payout=0, status="pending")
    return out


def normalize(race):
    """Update settlement only, leaving the published prediction and results intact."""
    pred = race["prediction"]
    new = fields(pred, race.get("result"))
    model = race.setdefault("modelMeta", {})
    existing = model.get("singleWin") or {}
    unified = model.get("unifiedMain") or {}
    if unified.get("version") == "unified-d3-main-v1" and existing.get("main") == new["winMain"]:
        meta = existing
    else:
        meta = single_metadata(pred)
    if race.get("result"):
        mains = meta.get("actionMains") or {"published-main": new["winMain"]}
        meta["actionReturns"] = {
            k: sum(int(x["payout"]) for x in race["result"]["winPayouts"]
                   if int(n) in [int(h) for h in x["horses"]]) / 100.0
            for k, n in mains.items()
        }
    race.update(new)
    model["singleWin"] = meta
    return race
