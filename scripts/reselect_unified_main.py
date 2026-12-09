#!/usr/bin/env python3
"""Replay one season on stored pre-race facts; preserve result and original picks."""
from __future__ import annotations
import argparse
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import resettle_all as settle_all
import unified_main as unified
import verify_public_history as verify
import update_races as legacy

ROOT = settle_all.ROOT
HISTORY = settle_all.HISTORY
LIVE = settle_all.LIVE
STATE = ROOT / "data/history_cache/unified_main_v1.json"
YEARS = (2022, 2023, 2024, 2025, 2026)


def state():
    if STATE.exists():
        data = settle_all.load(STATE)
        if data.get("version") == unified.VERSION:
            return data
    return {"version": unified.VERSION, "years": {}, "deployed": False}


def excluded(race):
    return (race.get("predictionDisabled") is True or race.get("predictionDisabledReason") == "新馬戦"
            or "新馬" in str(race.get("raceName", "")))


def replay(days):
    selector = unified.RollingRebuildSingleWin()
    changed = fallback = decisions = 0
    for d in sorted(days, key=lambda d: d["date"]):
        day = d["date"]
        selector.begin_day(day)
        pending = []
        for r in d["races"]:
            if excluded(r):
                continue
            old = deepcopy(r["prediction"])
            result = r.get("result")
            if result:
                legacy.validate_result_payload(result, r["raceId"])
            if not unified.applied(r):
                main, payload, rows = unified.rolling_decision(selector, day, r)
                unified.apply_choice(r, main, payload, retrospective=bool(result))
                fallback += int(not rows)
                if result and rows:
                    pending.append((r, payload, rows))
            elif result:
                # A newly published live prediction must not be silently reselected.
                meta = r["modelMeta"]["singleWin"]
                if r["modelMeta"].get("indexDetail", {}).get("horses"):
                    pending.append((r, meta, []))
            changed += int(old != r["prediction"])
            decisions += 1
            verify.check_unified_main(r)
        selector.finish_day(day, pending)
        print("REPLAY", day, "decisions", decisions, "changed", changed, flush=True)
    return changed, fallback


def run(year):
    progress = state()
    if str(year) in progress["years"]:
        return
    index = settle_all.load(HISTORY / "index.json")
    entries = {int(e["year"]): e for e in index["years"]}
    if year == 2026:
        data = settle_all.load(LIVE)
        days = [d for d in data["days"] if d["date"].startswith("2026-")]
        expected = sum(len(d["races"]) for d in days)
        shards = [(LIVE, data)]
    else:
        e = entries[year]
        shards = [(HISTORY / n, settle_all.load(HISTORY / n)) for n in e["files"]]
        days = [d for _, data in shards for d in data["days"]]
        expected = e["raceCount"]
    if not days or len({d["date"] for d in days}) != len(days):
        raise ValueError("Missing or duplicate dates")
    changed, fallback = replay(days)
    t = settle_all.new_totals()
    settle_all.update(days, t, set(), historical=year != 2026)
    if t["races"] != expected:
        raise ValueError(f"Race coverage changed: {year}")
    summary = settle_all.summary(t)
    if year == 2026:
        verify.check_live(shards[0][1], verify.read_coverage())
    else:
        if t["finished"] != e["summary"]["finishedCount"] or len(days) != e["dateCount"]:
            raise ValueError("Historical prediction/date coverage changed")
        e["summary"] = summary
        e["totals"] = {k: t[k] for k in ("winStake", "winReturn", "triStake", "triReturn")}
        e["version"] = str(e["version"]) + "-" + unified.VERSION
        e["mainSelection"] = unified.VERSION
    for path, data in shards:
        settle_all.write(path, data)
    if year != 2026:
        settle_all.write(HISTORY / "index.json", index)
    progress["years"][str(year)] = {**t, **summary, "roleChanged": changed, "fallbackCount": fallback}
    progress["updatedAt"] = datetime.now(timezone.utc).isoformat()
    settle_all.write(STATE, progress)
    print("YEAR COMPLETE", year, progress["years"][str(year)], flush=True)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--next", action="store_true")
    p.add_argument("--year", type=int, choices=YEARS)
    a = p.parse_args()
    if a.next:
        s = state()
        print(next((y for y in YEARS if str(y) not in s["years"]), 0))
    elif a.year:
        run(a.year)
    else:
        p.error("choose --next or --year")


if __name__ == "__main__":
    main()
