"""Build small prediction-list payloads from the exact published race snapshot.

Original race and research data are never modified. Legacy races without saved
predictions retain index metadata for the browser's existing fallback.
"""
import argparse
import json
from pathlib import Path

RACE_FIELDS = (
    "raceId", "horseCount", "horseNames", "horseFrames", "venue", "raceNo",
    "raceName", "danger", "prediction", "result", "predictionDisabledReason",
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
    }}
    return out

def compact_payload(data):
    out = {"days": [
        {"date": day["date"], "races": [compact_race(race) for race in day["races"]]}
        for day in data["days"]
    ]}
    if "productionReplay" in data:
        out["productionReplay"] = data["productionReplay"]
    return out

def build(root):
    data = root / "data"
    dest = data / "race_lists"
    dest.mkdir(parents=True, exist_ok=True)
    sources = [(data / "races.json", dest / "live.json")]
    sources += [(p, dest / p.name) for p in sorted((data / "history_years").glob("????-??.json"))]
    original_size = compact_size = 0
    for source, target in sources:
        raw = source.read_bytes()
        compact = compact_payload(json.loads(raw))
        payload = json.dumps(compact, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        target.write_bytes(payload)
        original_size += len(raw)
        compact_size += len(payload)
    print(f"Prediction lists: {len(sources)} files, {original_size:,} -> {compact_size:,} bytes")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    build(parser.parse_args().root)
