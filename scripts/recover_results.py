#!/usr/bin/env python3
"""Retry old prepared days without changing any predictions.

Each date remains atomic via the production result updater. Persist attempt order
so a permanently unavailable date cannot starve the remaining backlog.
"""
from __future__ import annotations

import argparse
import json
from datetime import date, datetime
from pathlib import Path

import update_races as legacy
import update_races_v2 as updater

STATE = legacy.DATA_PATH.parent / "result_recovery.json"
START = date(2026, 9, 1)


def needs_result(race):
    result = race.get("result") or {}
    debut = updater.is_debut_race_record(race) or race.get("predictionDisabled") is True
    if race.get("status") not in ({"result-only"} if debut else {"hit", "miss"}):
        return True
    if not debut and "winReturn" not in race:
        return True
    try:
        legacy.validate_result_payload(result, race.get("raceId", "?"))
    except (ValueError, TypeError, KeyError):
        return True
    return False


def pending_days(data, cutoff, attempts, start=START, *, predictions=False):
    pending = []
    if predictions:
        from recover_missing_predictions import needs_prediction
    for day in data.get("days", []):
        try:
            target = date.fromisoformat(day["date"])
        except (ValueError, KeyError):
            continue
        if start <= target <= cutoff and any(needs_result(r) or (predictions and needs_prediction(r)) for r in day.get("races", [])):
            pending.append(target.isoformat())
    return sorted(set(pending), key=lambda d: (attempts.get(d, {}).get("lastAttempt", ""), d))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", required=True, help="Latest completed date")
    parser.add_argument("--diagnostics", required=True)
    parser.add_argument("--max-days", type=int, default=3)
    args = parser.parse_args()
    cutoff = date.fromisoformat(args.date)
    if cutoff > datetime.now(legacy.JST).date():
        raise ValueError("Cannot recover future results")
    state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    attempts = state.get("attempts", {})
    data = legacy.load_data()
    queue = pending_days(data, cutoff, attempts)
    reports = []
    changed = 0
    for iso in queue[:max(0, args.max_days)]:
        target = date.fromisoformat(iso)
        diag = {"target": iso, "races": [], "mode": "result"}
        try:
            # The updater stages a complete date and rejects unresolved races.
            count = updater.result_day(data, target, diag)
            if count:
                legacy.save_data(data)
                changed += count
            diag["success"] = True
        except Exception as exc:
            diag["success"] = False
            diag["fatalError"] = str(exc)
            # Discard in-memory changes after a failed date.
            data = legacy.load_data()
        attempts[iso] = {
            "lastAttempt": datetime.now(legacy.JST).isoformat(timespec="seconds"),
            "success": diag["success"],
            "unresolvedRaceIds": diag.get("unresolvedRaceIds", []),
            "error": diag.get("fatalError", ""),
        }
        reports.append(diag)
    remaining = pending_days(legacy.load_data(), cutoff, attempts)
    state = {"attempts": attempts, "pendingDates": remaining, "cutoff": args.date}
    if queue or STATE.exists():
        STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    report = {"mode": "recovery", "target": args.date, "success": True,
              "publishBlocked": False, "changedRaces": changed, "dates": reports,
              "pendingDates": remaining, "unresolvedDates": [r["target"] for r in reports if not r["success"]]}
    updater.write_diagnostics(args.diagnostics, report)
    print(f"RECOVERY updated={changed} pending={len(remaining)} dates={remaining}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
