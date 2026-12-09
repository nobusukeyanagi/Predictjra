#!/usr/bin/env python3
"""Audit 2026 completed JRA days and repair only missing or unsettled records.

The fixed cutoff is the last completed day at the requested backfill. Normal
daily updates continue independently. Missing original predictions are explicitly
marked retrospective; existing valid predictions are not replaced.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import date, timedelta
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

import build_history_cache as facts
import resumable_history as checkpoints
import update_races as live
import settlement_rules as settlement
import rebuild_history as rebuild

ROOT = checkpoints.ROOT
DIR = checkpoints.STORE / "2026"
COVERAGE = DIR / "coverage.json"
CUTOFF = "2026-12-07"


def index_data(data):
    return {d["date"]: {r["raceId"]: r for r in d.get("races", [])}
            for d in data.get("days", []) if d["date"].startswith("2026-") and d["date"] <= CUTOFF}


def debut(race):
    return race.get("predictionDisabled") is True or "新馬" in str(race.get("raceName", ""))


def usable_prediction(race):
    if debut(race):
        return True
    p = race.get("prediction") or {}
    return len(p.get("axes", [])) == 2 and bool(p.get("opponents"))


def settled(race):
    if not race or not usable_prediction(race):
        return False
    try:
        live.validate_result_payload(race.get("result"), race.get("raceId", "?"))
        if debut(race):
            return (race.get("status") == "result-only" and not race.get("prediction")
                    and not race.get("stake") and not race.get("winStake"))
        p = race["prediction"]
        main = settlement.main_horse(p)
        result = race["result"]
        w = sum(int(x["payout"]) for x in result["winPayouts"] if main in x["horses"])
        t = sum(int(x["payout"]) for x in result["trifectas"] if live.combo_is_covered(p, x["horses"]))
        return (race.get("status") == ("hit" if t else "miss")
                and race.get("winMain") == main and race.get("winStake") == 100 and race.get("stake") == live.stake_for_prediction(p)
                and race.get("winReturn") == w and race.get("payout") == t)
    except (ValueError, TypeError, KeyError, IndexError):
        return False


def fix_result(race, result, source):
    r = deepcopy(race)
    live.validate_result_payload(result, r["raceId"])
    r["result"] = result
    r["trifectaPayouts"] = [int(x["payout"]) for x in result["trifectas"]]
    r["dataSources"] = {**r.get("dataSources", {}), "result": source}
    if debut(r):
        r.update(prediction=None, danger=[], predictionDisabled=True, predictionDisabledReason="新馬戦",
                 status="result-only", payout=0, stake=0, winReturn=0, winStake=0)
    else:
        p = r["prediction"]
        main = settlement.main_horse(p)
        t = sum(int(x["payout"]) for x in result["trifectas"] if live.combo_is_covered(p, x["horses"]))
        w = sum(int(x["payout"]) for x in result["winPayouts"] if main in x["horses"])
        r.update(status="hit" if t else "miss", payout=t, stake=live.stake_for_prediction(p),
                 winMain=main, winReturn=w, winStake=100)
        settlement.normalize(r)
    if not settled(r):
        raise ValueError("Recovered record failed final settlement checks")
    return r


def make_plan():
    html = facts._request_web(checkpoints.CALENDAR.format(year=2026), attempts=2)
    days = [d for d in checkpoints.calendar_dates(html, 2026) if d <= CUTOFF]
    if not days or date.fromisoformat(days[-1]) < date.fromisoformat(CUTOFF) - timedelta(days=3):
        raise RuntimeError("Racing Viewer calendar is stale through cutoff")
    manifest = checkpoints.read(ROOT / "data/history_cache/manifest.json", {})
    days = sorted(set(days) | {d for d in manifest.get("safeDates", []) if d.startswith("2026-") and d <= CUTOFF})
    return days


def enumerate_ids(day, known_count, observed):
    target = date.fromisoformat(day)
    def valid(ids):
        return checkpoints.valid_ids(ids, 2026) and (not known_count or len(ids) == known_count)
    official = []
    errors = []
    try:
        official, url = facts.discover_jra_calendar_race_ids(target)
        # Exact authoritative date-specific program, not a synthetic 12-race list.
        if valid(official) and not (set(observed) - set(official)):
            return sorted(official), url
    except Exception as e:
        errors.append(str(e))
    alternatives = []
    for name, fetch in [
        ("JRA Racing Viewer", lambda: checkpoints.viewer_race_ids(facts._request_web(
            checkpoints.CALENDAR.format(year=2026) + target.strftime("%m%d") + "/index.html", attempts=2), target)),
        ("netkeiba result list", lambda: facts.discover_db_race_ids(target)),
    ]:
        try:
            ids = sorted(fetch())
            if valid(ids):
                if valid(official) and ids == sorted(official):
                    return ids, "JRA + " + name
                alternatives.append((ids, name))
        except Exception as e:
            errors.append(str(e))
    if len(alternatives) == 2 and alternatives[0][0] == alternatives[1][0] and not (set(observed) - set(alternatives[0][0])):
        return alternatives[0][0], "JRA Racing Viewer + netkeiba"
    raise ValueError("Unverified or conflicting race enumeration: " + " | ".join(errors)[:1200])


def report(state, data):
    actual = index_data(data)
    expected = state.get("expectedByDate", {})
    missing = {}
    unexpected = {}
    invalid = {}
    for day, ids in expected.items():
        found = actual.get(day, {})
        absent = sorted(set(ids) - set(found))
        extra = sorted(set(found) - set(ids))
        unfinished = sorted(rid for rid in set(ids) & set(found) if not settled(found[rid]))
        if absent: missing[day] = absent
        if extra: unexpected[day] = extra
        if unfinished: invalid[day] = unfinished
    for day in set(actual) - set(state.get("dates", [])):
        if actual[day]:
            unexpected[day] = sorted(actual[day])
    flat = [rid for d in expected.values() for rid in d]
    raw_days = [d for d in data.get("days", []) if d["date"].startswith("2026-") and d["date"] <= CUTOFF]
    from collections import Counter
    duplicate_dates = sorted(d for d, n in Counter(d["date"] for d in raw_days).items() if n > 1)
    duplicate_ids = sorted(r for r, n in Counter(r["raceId"] for d in raw_days for r in d.get("races", [])).items() if n > 1)
    state.update(missing=missing, unexpected=unexpected, unsettled=invalid,
                 duplicateDates=duplicate_dates, duplicateRaceIds=duplicate_ids,
                 expectedCount=len(flat), enumeratedDays=len(expected),
                 complete=bool(state.get("dates")) and set(state["dates"]) == set(expected)
                 and len(flat) == len(set(flat)) and not missing and not invalid and not unexpected
                 and not duplicate_dates and not duplicate_ids,
                 updatedAt=checkpoints.now())
    checkpoints.write(COVERAGE, state)
    print("2026 COVERAGE", json.dumps({k: v for k, v in state.items() if k not in ("dates", "expectedByDate", "sources", "attempts")}, ensure_ascii=False), flush=True)
    return state


def audit(minutes):
    state = checkpoints.read(COVERAGE, {}) or {}
    data = live.load_data()
    actual = index_data(data)
    if state.get("cutoff") != CUTOFF or not state.get("dates"):
        state = {"cutoff": CUTOFF, "dates": make_plan(), "expectedByDate": {}, "sources": {}, "errors": {}, "attempts": {}}
        checkpoints.write(COVERAGE, state)
    counts = checkpoints.read(ROOT / "data/history_cache/manifest.json", {}).get("dateRaceCounts", {})
    deadline = time.monotonic() + minutes * 60
    remaining = sorted(set(state["dates"]) - set(state["expectedByDate"]),
                       key=lambda d: (state["attempts"].get(d, ""), d in actual, d))
    for day in remaining:
        if time.monotonic() >= deadline:
            break
        state["attempts"][day] = checkpoints.now()
        try:
            ids, source = enumerate_ids(day, counts.get(day), actual.get(day, {}))
            state["expectedByDate"][day] = ids
            state["sources"][day] = source
            state["errors"].pop(day, None)
            print("ENUMERATED", day, len(ids), source, flush=True)
        except Exception as e:
            state["errors"][day] = str(e)[:1500]
            print("ENUMERATION RETRY", day, e, flush=True)
        checkpoints.write(COVERAGE, state)
    report(state, data)


def fetch_gap(source, minutes):
    state = report(checkpoints.read(COVERAGE, {}) or {}, live.load_data())
    if not state.get("dates"):
        return
    actual = index_data(live.load_data())
    queue = sorted(set(state["missing"]) | set(state["unsettled"]),
                   key=lambda d: ((checkpoints.read(DIR / (d + ".json"), {}) or {}).get("lastAttempt", ""), d))
    if not queue:
        return
    deadline = time.monotonic() + minutes * 60
    # One date per run; persist every successful race before any rebuild.
    day = queue[0]
    path = DIR / (day + ".json")
    rec = checkpoints.read(path, {}) or {"date": day, "pairs": {}, "results": {}, "errors": {}}
    rec["lastAttempt"] = checkpoints.now()
    for rid in sorted(set(state["missing"].get(day, [])) | set(state["unsettled"].get(day, []))):
        if time.monotonic() >= deadline:
            break
        original = actual.get(day, {}).get(rid)
        try:
            if original and usable_prediction(original):
                if rid not in rec["results"]:
                    result, url = live.fetch_result(rid, date.fromisoformat(day))
                    if not result:
                        raise ValueError("No validated official result")
                    fix_result(original, result, url)
                    rec["results"][rid] = {"result": result, "source": url}
            elif rid not in rec["pairs"]:
                result, payout, url = checkpoints.obtain(source, rid, day)
                rec["pairs"][rid] = {"result": result.to_csv(index=False), "payout": payout.to_csv(index=False), "source": url}
            rec["errors"].pop(rid, None)
            print("GAP FACT READY", day, rid, flush=True)
        except Exception as e:
            rec["errors"][rid] = str(e)[:1500]
            print("GAP RETRY", day, rid, e, flush=True)
        checkpoints.write(path, rec)


def save_source_pair(source, day, rid, pair):
    result, payout, card = checkpoints.decode(pair, rid, day)
    compact = day.replace("-", "")
    files = [(source / "data/race_results/2026" / (rid + ".csv"), result),
             (source / "data/race_payouts" / (rid + ".csv"), payout),
             (source / "data/race_cards" / compact / (rid + ".csv"), card),
             (source / "data/predictions" / compact / (rid + ".csv"), facts.synthesize_runner_snapshot(card, rid))]
    for path, frame in files:
        path.parent.mkdir(parents=True, exist_ok=True)
        frame.to_csv(path, index=False, encoding="utf-8-sig")
    return str(card["race_name"].iloc[0])


def reconstruct(source, day, pairs):
    compact = day.replace("-", "")
    # Work only on the requested missing rows; ignore upstream model outputs.
    for kind in ("race_cards", "predictions"):
        shutil.rmtree(source / "data" / kind / compact, ignore_errors=True)
    names = {rid: save_source_pair(source, day, rid, pair) for rid, pair in pairs.items()}
    if all("新馬" in n for n in names.values()):
        return {rid: rebuild.build_debut_result_only(source, day, source / "data/predictions" / compact / (rid + ".csv")) for rid in pairs}
    with tempfile.TemporaryDirectory(prefix="gap-rebuild-") as temp:
        work = Path(temp)
        (work / "races.json").write_text('{"days":[]}\n')
        candidate = ROOT / "scripts/prediction_logic_candidate.py"
        original = candidate.read_bytes()
        try:
            candidate.write_bytes((ROOT / "scripts/prediction_logic_production.py").read_bytes())
            subprocess.run([sys.executable, str(ROOT / "scripts/rebuild_history.py"),
                "--source-root", str(source), "--scope", "range", "--start-date", day, "--end-date", day,
                "--data-path", str(work / "races.json"), "--audit-path", str(work / "audit.json"),
                "--pop-model-path", str(work / "pop.json"), "--pop-model-bin-path", str(work / "pop.joblib"),
                "--time-baseline-path", str(work / "time.json"), "--diagnostic-path", str(work / "diag.json")],
                check=True, cwd=ROOT, timeout=1200)
        finally:
            candidate.write_bytes(original)
        rows = {r["raceId"]: r for d in json.loads((work / "races.json").read_text())["days"] for r in d["races"]}
        if set(rows) != set(pairs):
            raise ValueError("Rebuild did not return exactly the requested gap races")
        return rows


def apply(source):
    state = report(checkpoints.read(COVERAGE, {}) or {}, live.load_data())
    data = live.load_data()
    actual = index_data(data)
    queue = sorted(set(state["missing"]) | set(state["unsettled"]),
                   key=lambda d: ((checkpoints.read(DIR / (d + ".json"), {}) or {}).get("lastApplyAttempt", ""), d))
    for day in queue:
        path = DIR / (day + ".json")
        rec = checkpoints.read(path, {}) or {}
        wanted = set(state["missing"].get(day, [])) | set(state["unsettled"].get(day, []))
        rows = {}
        for rid in wanted & set(rec.get("results", {})):
            if rid in actual.get(day, {}) and usable_prediction(actual[day][rid]):
                item = rec["results"][rid]
                rows[rid] = fix_result(actual[day][rid], item["result"], item["source"])
        pairs = {rid: rec["pairs"][rid] for rid in wanted & set(rec.get("pairs", {}))
                 if not actual.get(day, {}).get(rid) or not usable_prediction(actual[day][rid])}
        if pairs:
            rec["lastApplyAttempt"] = checkpoints.now()
            checkpoints.write(path, rec)
            try:
                restored = reconstruct(source, day, pairs)
                staged = {}
                for rid, row in restored.items():
                    row["historicalReconstruction"] = True
                    row["dataSources"] = {**row.get("dataSources", {}), "result": pairs[rid]["source"],
                                          "prediction": "retrospective reconstruction; not a previously published prediction"}
                    if not settled(row):
                        raise ValueError(f"Invalid reconstructed race {rid}")
                    staged[rid] = row
                rows.update(staged)
                rec.pop("rebuildError", None)
            except Exception as exc:
                rec["rebuildError"] = str(exc)[:2000]
                print("REBUILD RETRY", day, exc, flush=True)
            checkpoints.write(path, rec)
            # Bound the expensive reconstruction to one date per run; failed dates rotate.
            if not rows:
                break
        if not rows:
            continue
        target = live.find_day(data, date.fromisoformat(day), create=True)
        current = {r["raceId"]: r for r in target["races"]}
        for rid, row in rows.items():
            # Never overwrite a valid already-published prediction/result pair.
            if not settled(current.get(rid)):
                current[rid] = row
        target["races"] = list(current.values())
        live.save_data(data)
        print("APPLIED", day, len(rows), flush=True)
        break
    report(state, live.load_data())


def main():
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=("audit", "fetch", "apply"))
    p.add_argument("--source", type=Path)
    p.add_argument("--minutes", type=int, default=10)
    a = p.parse_args()
    if a.mode == "audit":
        audit(a.minutes)
    elif a.mode == "fetch":
        fetch_gap(a.source, a.minutes)
    else:
        apply(a.source)


if __name__ == "__main__":
    main()
