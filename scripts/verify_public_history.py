#!/usr/bin/env python3
"""Verify the published site rather than merely the success of a deploy job."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import time
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / "data/history_years"
BASE = "https://nobusukeyanagi.github.io/Predictjra/"
TOTALS = {2022: 3456, 2023: 3456, 2024: 3454, 2025: 3455}


def load_index():
    return json.loads((ARCHIVE / "index.json").read_text(encoding="utf-8"))


def local_complete(index):
    entries = {int(e["year"]): e for e in index.get("years", [])}
    return all(entries.get(y, {}).get("raceCount") == count for y, count in TOTALS.items()) and 2022 in entries.get(2023, {}).get("priorCheckpointYears", [])


def remote(path):
    url = BASE + path + "?verify=" + str(time.time_ns())
    request = Request(url, headers={"Cache-Control": "no-cache", "User-Agent": "Predictjra-publication-verifier/1.0"})
    with urlopen(request, timeout=45) as response:
        return response.read()


def verify():
    index = load_index()
    if not local_complete(index):
        raise ValueError("Annual archive coverage incomplete")
    entries = {int(e["year"]): e for e in index["years"]}
    if json.loads(remote("data/history_years/index.json")) != index:
        raise ValueError("Public index does not match repository")
    checked = {}
    for y, count in TOTALS.items():
        entry = entries[y]
        ids = set()
        dates = set()
        total_predicted = total_hits = total_win = total_win_stake = total_tri = total_tri_stake = 0
        files = entry.get("files", [])
        if set(files) != {f"{y}-{m:02d}.json" for m in range(1, 13)}:
            raise ValueError(f"Missing monthly file {y}")
        for name in files:
            expected = (ARCHIVE / name).read_bytes()
            actual = remote("data/history_years/" + name)
            if hashlib.sha256(expected).digest() != hashlib.sha256(actual).digest():
                raise ValueError(f"Public file mismatch: {name}")
            for day in json.loads(actual)["days"]:
                if day["date"] in dates or not day["date"].startswith(name[:7]):
                    raise ValueError("Duplicate or misplaced date")
                dates.add(day["date"])
                for r in day["races"]:
                    rid = r["raceId"]
                    if rid in ids or not rid.startswith(str(y)):
                        raise ValueError("Duplicate or wrong-year race")
                    ids.add(rid)
                    result = r.get("result") or {}
                    if not all(result.get(k) for k in ("places", "winPayouts", "trifectas")):
                        raise ValueError(f"Missing result {rid}")
                    if r.get("predictionDisabled"):
                        if r.get("prediction") or r.get("winStake") or r.get("stake"):
                            raise ValueError(f"Invalid result-only race {rid}")
                        continue
                    if r.get("status") not in ("hit", "miss") or len((r.get("prediction") or {}).get("axes", [])) != 2:
                        raise ValueError(f"Missing prediction {rid}")
                    if r.get("winStake") != 100 or r.get("stake", 0) <= 0:
                        raise ValueError(f"Invalid stake {rid}")
                    total_predicted += 1
                    total_hits += int(r["winReturn"] > 0 or r["payout"] > 0)
                    total_win += r["winReturn"]
                    total_win_stake += r["winStake"]
                    total_tri += r["payout"]
                    total_tri_stake += r["stake"]
        if len(ids) != count or len(dates) != entry["dateCount"]:
            raise ValueError(f"Annual coverage mismatch {y}: {len(ids)}")
        summary = entry["summary"]
        if (summary["hits"], summary["predictedCount"], summary["finishedCount"]) != (total_hits, total_predicted, total_predicted):
            raise ValueError(f"Annual summary count mismatch {y}")
        if abs(summary["winRecovery"] - 100 * total_win / total_win_stake) > 1e-7 or abs(summary["triRecovery"] - 100 * total_tri / total_tri_stake) > 1e-7:
            raise ValueError(f"Annual ROI mismatch {y}")
        checked[str(y)] = {"raceCount": len(ids), "dateCount": len(dates), "predictedCount": total_predicted}
        print(f"PUBLIC VERIFIED {y}: {len(ids)} races", flush=True)
    app = remote("app.js").decode("utf-8")
    for marker in ("renderYearSummary", "renderYearGroup", "loadYearArchive", "history_years/"):
        if marker not in app:
            raise ValueError(f"Public app missing archive support: {marker}")
    # Verify the 2026 live file is served and is valid; full race coverage is audited
    # separately against the official calendar, not inferred from presence alone.
    live = json.loads(remote("data/races.json"))
    live_days = [d for d in live.get("days", []) if d["date"].startswith("2026-")]
    if not live_days or not all(d.get("races") for d in live_days):
        raise ValueError("Public live data missing")
    return {"archives": checked, "live2026Dates": len(live_days), "live2026Races": sum(len(d["races"]) for d in live_days),
            "indexSha256": hashlib.sha256((ARCHIVE / "index.json").read_bytes()).hexdigest()}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--ready", action="store_true")
    p.add_argument("--output", type=Path)
    args = p.parse_args()
    if args.ready:
        print("true" if local_complete(load_index()) else "false")
        return
    report = verify()
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
