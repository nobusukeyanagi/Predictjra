"""Build small prediction-list payloads from the exact published race snapshot.

Original race and research data are never modified. Legacy races without saved
predictions retain index metadata for the browser's existing fallback.
"""
import argparse
import json
from pathlib import Path
from jra_grade_catalogue import catalogue, lookup
from race_grade_backfill import stored, known

RACE_FIELDS = (
    "raceId", "horseCount", "horseNames", "horseFrames", "venue", "raceNo",
    "raceName", "raceGrade", "grade", "classHint", "raceClass", "danger", "prediction", "result", "predictionDisabledReason",
    "predictionDisabled", "status",
)

def compact_race(race):
    out = {key: race[key] for key in RACE_FIELDS if key in race}
    meta = race.get("modelMeta")
    if not isinstance(meta, dict):
        return out
    detail = meta.get("indexDetail")
    if not isinstance(detail, dict):
        return out
    # A missing saved prediction may still require the legacy fallback model.
    if not race.get("prediction") and not (
        race.get("predictionDisabled") is True
        or race.get("predictionDisabledReason") == "新馬戦"
        or "新馬" in str(detail.get("title", ""))
        or "新馬" in str(race.get("raceName", ""))
    ):
        out["modelMeta"] = meta
        return out
    out["modelMeta"] = {"indexDetail": {
        "title": detail.get("title", ""),
        "horseCount": detail.get("horseCount") or race.get("horseCount") or len(detail.get("horses") or []),
        "prediction": {"excluded": (detail.get("prediction") or {}).get("excluded", [])},
        "raceConditions": {key: (detail.get("raceConditions") or {})[key] for key in ("grade", "raceClass") if key in (detail.get("raceConditions") or {})},
    }}
    return out

def compact_payload(data, grades=None, saved=None):
    grades = grades or {}
    saved = saved or {}
    days = []
    for day in data["days"]:
        races = []
        for race in day["races"]:
            item = compact_race(race)
            official = lookup(grades, day["date"], race)
            record = saved.get(str(race.get("raceId")), {})
            verified = record.get("grade") if record.get("date") == day["date"] else None
            resolved = official or verified or known(race)
            if resolved:
                item["raceGrade"] = resolved
            races.append(item)
        days.append({"date": day["date"], "races": races})
    out = {"days": days}
    if "productionReplay" in data:
        out["productionReplay"] = data["productionReplay"]
    return out

def build(root):
    data = root / "data"
    dest = data / "race_lists"
    dest.mkdir(parents=True, exist_ok=True)
    sources = [(data / "races.json", dest / "live.json")]
    sources += [(p, dest / p.name) for p in sorted((data / "history_years").glob("????-??.json"))]
    live = json.loads(sources[0][0].read_bytes())
    years = {int(day['date'][:4]) for day in live['days']}
    years.update(int(p.name[:4]) for p, _ in sources[1:])
    grades = catalogue(years)
    saved = stored()
    original_size = compact_size = 0
    for source, target in sources:
        raw = source.read_bytes()
        compact = compact_payload(json.loads(raw), grades, saved)
        payload = json.dumps(compact, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        target.write_bytes(payload)
        original_size += len(raw)
        compact_size += len(payload)
    print(f"Prediction lists: {len(sources)} files, {original_size:,} -> {compact_size:,} bytes")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    build(parser.parse_args().root)
