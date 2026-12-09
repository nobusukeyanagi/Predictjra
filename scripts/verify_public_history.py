#!/usr/bin/env python3
"""Verify the published site rather than merely the success of a deploy job."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import time
from urllib.request import Request, urlopen
import settlement_rules as settlement

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / "data/history_years"
BASE = "https://nobusukeyanagi.github.io/Predictjra/"
TOTALS = {2022: 3456, 2023: 3456, 2024: 3454, 2025: 3455}
COVERAGE = ROOT / "data/history_cache/backfill/2026/coverage.json"
CUTOFF = "2026-12-07"


def read_coverage():
    return json.loads(COVERAGE.read_text(encoding="utf-8")) if COVERAGE.is_file() else {}


def live_coverage_ready():
    c = read_coverage()
    return c.get("complete") is True and c.get("cutoff") == CUTOFF


def check_live(data, coverage):
    expected = coverage.get("expectedByDate", {})
    days = {}
    ids = set()
    total = predicted = reconstructed = 0
    for d in data.get("days", []):
        day = d["date"]
        if not day.startswith("2026-") or day > CUTOFF:
            continue
        if day in days:
            raise ValueError(f"Duplicate live date {day}")
        rows = d.get("races", [])
        days[day] = {r["raceId"] for r in rows}
        if len(days[day]) != len(rows):
            raise ValueError(f"Duplicate live race on {day}")
        for r in rows:
            rid = r["raceId"]
            if rid in ids:
                raise ValueError(f"Duplicate live race ID {rid}")
            ids.add(rid)
            total += 1
            result = r.get("result") or {}
            if not all(result.get(k) for k in ("places", "winPayouts", "trifectas")):
                raise ValueError(f"Missing live result {rid}")
            if r.get("predictionDisabled") or "新馬" in str(r.get("raceName", "")):
                if r.get("status") != "result-only" or r.get("prediction") or r.get("stake") or r.get("winStake"):
                    raise ValueError(f"Invalid live result-only row {rid}")
                continue
            p = r.get("prediction") or {}
            axes = p.get("axes", [])
            opponents = p.get("opponents", [])
            if len(axes) != 2 or not opponents or r.get("winStake") != 100:
                raise ValueError(f"Missing live prediction {rid}")
            main = settlement.main_horse(p)
            win = sum(int(x["payout"]) for x in result["winPayouts"] if main in x["horses"])
            tri = sum(int(x["payout"]) for x in result["trifectas"] if set(axes).issubset(set(x["horses"])) and len(set(opponents) & set(x["horses"])) == 1)
            if r.get("winMain") != main or r.get("winReturn") != win or r.get("payout") != tri or r.get("stake") != 600 * len(opponents) or r.get("status") != ("hit" if tri else "miss"):
                raise ValueError(f"Incorrect live returns {rid}")
            predicted += 1
            reconstructed += int(r.get("historicalReconstruction") is True)
    if set(days) != set(expected) or any(days[d] != set(expected[d]) for d in days):
        raise ValueError("Public 2026 dates/race IDs do not match official coverage")
    return {"raceCount": total, "dateCount": len(days), "predictedCount": predicted, "reconstructedCount": reconstructed, "cutoff": CUTOFF}



def load_index():
    return json.loads((ARCHIVE / "index.json").read_text(encoding="utf-8"))


def local_complete(index):
    entries = {int(e["year"]): e for e in index.get("years", [])}
    return all(entries.get(y, {}).get("raceCount") == count for y, count in TOTALS.items()) and 2022 in entries.get(2023, {}).get("priorCheckpointYears", []) and live_coverage_ready()


def remote(path):
    url = BASE + path + "?verify=" + str(time.time_ns())
    request = Request(url, headers={"Cache-Control": "no-cache", "User-Agent": "Predictjra-publication-verifier/1.0"})
    with urlopen(request, timeout=45) as response:
        return response.read()


def check_unified_main(r):
    if r.get("predictionDisabled") or "新馬" in str(r.get("raceName", "")):
        return
    from unified_main import VERSION, promote
    record = (r.get("modelMeta") or {}).get("unifiedMain") or {}
    main = settlement.main_horse(r["prediction"])
    production=(r.get("modelMeta") or {}).get("labProduction")
    if production:
        if production.get("version")!="promotion-v1" or r.get("winMain")!=main or not production.get("eventId"):
            raise ValueError(f"Promoted main mismatch {r.get('raceId')}")
        if not set(r["prediction"]["axes"]+r["prediction"]["opponents"])<=set(int(h["no"]) for h in (r.get("modelMeta") or {}).get("indexDetail",{}).get("horses",[])):
            raise ValueError(f"Promoted horse outside field {r.get('raceId')}")
    else:
        if record.get("version") != VERSION or record.get("main") != main or r.get("winMain") != main:
            raise ValueError(f"Unified main missing {r.get('raceId')}")
        if promote(record["basePrediction"], main) != r["prediction"]:
            raise ValueError(f"Selected set/axis rule mismatch {r.get('raceId')}")
    detail = (r.get("modelMeta") or {}).get("indexDetail") or {}
    if detail.get("prediction") and (detail["prediction"].get("axes") != r["prediction"]["axes"] or detail["prediction"].get("opponents") != r["prediction"]["opponents"]):
        raise ValueError(f"Index display prediction mismatch {r.get('raceId')}")
    if any(r.get(k) != v for k, v in settlement.fields(r["prediction"], r.get("result")).items()):
        raise ValueError(f"Unified main settlement mismatch {r.get('raceId')}")


def verify(unified=False):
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
                    if unified:
                        check_unified_main(r)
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
                    fields = settlement.fields(r["prediction"], result)
                    if any(r.get(k) != v for k, v in fields.items()):
                        raise ValueError(f"Incorrect historical returns {rid}")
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
    live = json.loads(remote("data/races.json"))
    live_checked = check_live(live, read_coverage())
    if unified:
        for d in live.get("days", []):
            for r in d.get("races", []):
                check_unified_main(r)
    print("PUBLIC VERIFIED 2026:", live_checked, flush=True)
    return {"archives": checked, "live2026": live_checked,
            "indexSha256": hashlib.sha256((ARCHIVE / "index.json").read_bytes()).hexdigest()}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--ready", action="store_true")
    p.add_argument("--unified-main", action="store_true")
    p.add_argument("--output", type=Path)
    args = p.parse_args()
    if args.ready:
        print("true" if local_complete(load_index()) else "false")
        return
    report = verify(unified=args.unified_main)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
