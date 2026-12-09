#!/usr/bin/env python3
"""Recompute settlement from unchanged predictions and official payouts; no downloads."""
from __future__ import annotations
import argparse
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import settlement_rules as settlement
import update_races as legacy
import verify_public_history as verify

ROOT = Path(__file__).resolve().parents[1]
HISTORY = ROOT / "data/history_years"
LIVE = ROOT / "data/races.json"
STATE = ROOT / "data/history_cache/settlement_v1.json"


def load(p):
    return json.loads(p.read_text(encoding="utf-8"))


def write(p, data):
    raw = (json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")
    if len(raw) >= 90 * 1024 * 1024:
        raise ValueError(f"File too large: {p}")
    p.parent.mkdir(parents=True, exist_ok=True)
    temp = p.with_suffix(".tmp")
    temp.write_bytes(raw)
    temp.replace(p)


def new_totals():
    return dict(races=0, predicted=0, finished=0, hits=0, winHits=0, triHits=0,
                winStake=0, winReturn=0, triStake=0, triReturn=0, changed=0, triChanged=0)


def update(days, totals, seen, *, historical):
    for d in days:
        for r in d["races"]:
            rid = r["raceId"]
            if rid in seen:
                raise ValueError(f"Duplicate race: {rid}")
            seen.add(rid)
            totals["races"] += 1
            pred = r.get("prediction")
            result = r.get("result")
            if r.get("predictionDisabled") is True or r.get("predictionDisabledReason") == "新馬戦" or "新馬" in str(r.get("raceName", "")):
                if pred or r.get("winStake") or r.get("stake"):
                    raise ValueError(f"Debut prediction unexpectedly present: {rid}")
                if historical and not result:
                    raise ValueError(f"Missing debut result: {rid}")
                if result:
                    legacy.validate_result_payload(result, rid)
                continue
            if not pred:
                raise ValueError(f"Missing prediction: {rid}")
            totals["predicted"] += 1
            if historical and not result:
                raise ValueError(f"Missing result: {rid}")
            if result:
                legacy.validate_result_payload(result, rid)
            before = {k: r.get(k) for k in ("winMain", "winReturn", "winStake", "payout", "stake", "status")}
            old_tri = r.get("payout", 0)
            settlement.normalize(r)
            totals["changed"] += int(any(r.get(k) != v for k, v in before.items()))
            totals["triChanged"] += int(old_tri != r["payout"])
            if result:
                totals["finished"] += 1
                totals["winHits"] += int(r["winReturn"] > 0)
                totals["triHits"] += int(r["payout"] > 0)
                totals["hits"] += int(r["winReturn"] > 0 or r["payout"] > 0)
                totals["winStake"] += r["winStake"]
                totals["winReturn"] += r["winReturn"]
                totals["triStake"] += r["stake"]
                totals["triReturn"] += r["payout"]


def summary(t):
    return {"hits": t["hits"], "predictedCount": t["predicted"], "finishedCount": t["finished"],
            "winRecovery": 100 * t["winReturn"] / t["winStake"] if t["winStake"] else 0,
            "triRecovery": 100 * t["triReturn"] / t["triStake"] if t["triStake"] else 0}


def run():
    index = load(HISTORY / "index.json")
    seen = set()
    reports = {}
    staged = []
    for entry in index["years"]:
        year = str(entry["year"])
        t = new_totals()
        dates = set()
        for name in entry["files"]:
            path = HISTORY / name
            data = load(path)
            for d in data["days"]:
                if d["date"] in dates or not d["date"].startswith(name[:7]):
                    raise ValueError(f"Duplicate/misplaced date {d['date']}")
                dates.add(d["date"])
            update(data["days"], t, seen, historical=True)
            staged.append((path, data))
        if t["races"] != entry["raceCount"] or len(dates) != entry["dateCount"] or t["finished"] != entry["summary"]["finishedCount"]:
            raise ValueError(f"Coverage changed {year}")
        entry["summary"] = summary(t)
        entry["totals"] = {k: t[k] for k in ("winStake", "winReturn", "triStake", "triReturn")}
        if not str(entry["version"]).endswith("-" + settlement.VERSION):
            entry["version"] += "-" + settlement.VERSION
        reports[year] = {**t, **summary(t)}
        print("YEAR", year, reports[year], flush=True)
    data = load(LIVE)
    t = new_totals()
    update(data["days"], t, seen, historical=False)
    verify.check_live(data, verify.read_coverage())
    reports["2026"] = {**t, **summary(t)}
    print("LIVE", reports["2026"], flush=True)
    # Stage/validate every year before changing any repository file. One Git commit
    # publishes the matching monthly shards, annual index and live data atomically.
    for path, obj in staged:
        write(path, obj)
    write(HISTORY / "index.json", index)
    write(LIVE, data)
    report = {"version": settlement.VERSION, "deployed": False, "years": reports,
              "totalRaces": len(seen), "updatedAt": datetime.now(timezone.utc).isoformat()}
    write(STATE, report)
    print("ALL RACES", len(seen), flush=True)


if __name__ == "__main__":
    run()
