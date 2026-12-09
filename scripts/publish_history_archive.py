#!/usr/bin/env python3
"""Publish validated reconstructed historical predictions without touching live races."""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from collections import defaultdict
from pathlib import Path

import update_races as legacy
import settlement_rules as settlement


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n"
    encoded = body.encode("utf-8")
    if len(encoded) > 90 * 1024 * 1024:
        raise ValueError(f"{path}: exceeds safe GitHub file size")
    path.write_bytes(encoded)


def publish(rebuilt_path, manifest_path, output, first, last, version):
    rebuilt = load(rebuilt_path)
    manifest = load(manifest_path)
    safe = [d for d in manifest["safeDates"] if first <= int(d[:4]) <= last]
    counts = manifest["dateRaceCounts"]
    by_date = {}
    for day in rebuilt["days"]:
        if first <= int(day["date"][:4]) <= last:
            if day["date"] in by_date:
                raise ValueError(f"Duplicate date {day['date']}")
            by_date[day["date"]] = day
    if set(by_date) != set(safe):
        raise ValueError(f"Date coverage mismatch: missing {sorted(set(safe)-set(by_date))}")
    output.mkdir(parents=True, exist_ok=True)
    index_path = output / "index.json"
    index = load(index_path) if index_path.exists() else {"years": []}
    entries = {int(e["year"]): e for e in index["years"]}
    all_ids = set()
    for year in range(first, last + 1):
        days = sorted((v for d, v in by_date.items() if d.startswith(str(year))), key=lambda x: x["date"], reverse=True)
        if not days:
            raise ValueError(f"No safe dates for {year}")
        # All complete calendar years must span the year rather than silently publishing a partial year.
        if not days[0]["date"].startswith(f"{year}-12-") or not days[-1]["date"].startswith(f"{year}-01-"):
            raise ValueError(f"Incomplete year boundary {year}")
        hits = n = win = tri = tri_stake = races = 0
        months = defaultdict(list)
        for day in days:
            if len(day["races"]) != int(counts[day["date"]]):
                raise ValueError(f"Race count mismatch {day['date']}")
            months[day["date"][:7]].append(day)
            for race in day["races"]:
                rid = race["raceId"]
                if rid in all_ids or not rid.startswith(str(year)):
                    raise ValueError(f"Duplicate or wrong-year race ID {rid}")
                all_ids.add(rid)
                races += 1
                result = race.get("result")
                legacy.validate_result_payload(result, rid)
                if race.get("predictionDisabled") is True:
                    if race.get("prediction") or race.get("winStake") != 0 or race.get("stake") != 0 or race.get("status") != "result-only":
                        raise ValueError(f"Invalid excluded race {rid}")
                    continue
                if race.get("status") not in ("hit", "miss") or len((race.get("prediction") or {}).get("axes", [])) != 2:
                    raise ValueError(f"Missing settled prediction {rid}")
                if race.get("winStake") != 100 or int(race.get("stake", 0)) <= 0:
                    raise ValueError(f"Invalid stake {rid}")
                main = settlement.main_horse(race["prediction"])
                if race.get("winMain") != main:
                    raise ValueError(f"Single-win main mismatch {rid}")
                expected_win = sum(int(row["payout"]) for row in result["winPayouts"] if main in row["horses"])
                expected_tri = sum(int(row["payout"]) for row in result["trifectas"] if legacy.combo_is_covered(race["prediction"], row["horses"]))
                if int(race["winReturn"]) != expected_win or int(race["payout"]) != expected_tri:
                    raise ValueError(f"Return mismatch {rid}")
                n += 1
                hits += int(expected_win > 0 or expected_tri > 0)
                win += expected_win
                tri += expected_tri
                tri_stake += int(race["stake"])
        files = []
        for month, group in sorted(months.items(), reverse=True):
            filename = month + ".json"
            write(output / filename, {"days": group, "reconstructed": True})
            files.append(filename)
        for old in output.glob(f"{year}-*.json"):
            if old.name not in files:
                old.unlink()
        entries[year] = {"year": year, "version": version, "files": files,
                         "reconstructed": True, "raceCount": races, "dateCount": len(days),
                         "summary": {"hits": hits, "predictedCount": n, "finishedCount": n,
                                     "winRecovery": 100 * win / (100 * n) if n else 0,
                                     "triRecovery": 100 * tri / tri_stake if tri_stake else 0},
                         "totals": {"winStake": 100 * n, "winReturn": win, "triStake": tri_stake, "triReturn": tri}}
        if "priorCheckpointYears" in manifest:
            entries[year]["priorCheckpointYears"] = manifest["priorCheckpointYears"]
            entries[year]["verifiedAnnualRaceCount"] = manifest["verifiedAnnualRaceCount"]
        print(f"Validated {year}: {len(days)} days / {races} races / {n} predictions")
    write(index_path, {"years": [entries[y] for y in sorted(entries, reverse=True)]})


def restore(cache_dir, output):
    manifest = load(cache_dir / "manifest.json")
    archive = manifest["archive"]
    names = [archive["path"]] if archive.get("path") else archive.get("parts", [])
    if not names:
        raise ValueError("No cache archive")
    digest = hashlib.sha256()
    with output.open("wb") as dest:
        for name in names:
            with (cache_dir / name).open("rb") as src:
                while chunk := src.read(1024 * 1024):
                    dest.write(chunk)
                    digest.update(chunk)
    if digest.hexdigest() != archive["sha256"]:
        raise ValueError("Cache SHA256 mismatch")


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    restore_p = sub.add_parser("restore")
    restore_p.add_argument("--cache", type=Path, required=True)
    restore_p.add_argument("--output", type=Path, required=True)
    pub = sub.add_parser("publish")
    pub.add_argument("--rebuilt", type=Path, required=True)
    pub.add_argument("--manifest", type=Path, required=True)
    pub.add_argument("--output", type=Path, required=True)
    pub.add_argument("--first", type=int, required=True)
    pub.add_argument("--last", type=int, required=True)
    pub.add_argument("--version", required=True)
    args = parser.parse_args()
    if args.cmd == "restore":
        restore(args.cache, args.output)
    else:
        publish(args.rebuilt, args.manifest, args.output, args.first, args.last, args.version)


if __name__ == "__main__":
    main()
