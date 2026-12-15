"""Build small prediction-list payloads from the exact published race snapshot.

Original race and research data are never modified. Legacy races without saved
predictions retain index metadata for the browser's existing fallback.
"""
import argparse
import hashlib
import json
from pathlib import Path
from jra_grade_catalogue import catalogue, lookup
from race_grade_backfill import stored, known, verified_grade, compare_grade

RACE_FIELDS = (
    "raceId", "horseCount", "horseNames", "horseFrames", "venue", "raceNo",
    "raceName", "raceGrade", "grade", "classHint", "raceClass", "danger", "prediction", "result", "predictionDisabledReason",
    "predictionDisabled", "status", "predictionRecovery",
)

def omit_redundant_frames(race, detail=None):
    """Only omit stored frame numbers when every displayed number is covered."""
    try:
        count = int((detail or {}).get("horseCount") or race.get("horseCount") or 0)
        if not 1 <= count <= 18:
            return False
        prediction = race.get("prediction") or {}
        result = race.get("result") or {}
        numbers = list(prediction.get("axes") or []) + list(prediction.get("opponents") or [])
        for group in result.get("places") or []:
            numbers.extend(group)
        for item in result.get("trifectas") or []:
            numbers.extend(item.get("horses") or [])
        numbers.extend((race.get("horseFrames") or {}).keys())
        return all(1 <= int(n) <= count and float(n) == int(n) for n in numbers)
    except (TypeError, ValueError, OverflowError, AttributeError):
        return False


def compact_race(race):
    out = {key: race[key] for key in RACE_FIELDS if key in race}
    # The list uses only these official outcome groups. Keep all original facts
    # in the source snapshot, but avoid transferring unrelated metadata.
    if isinstance(out.get("result"), dict):
        out["result"] = {key: out["result"][key] for key in ("places", "winPayouts", "trifectas", "settledPlaces") if key in out["result"]}
    if isinstance(out.get("prediction"), dict):
        out["prediction"] = {key: out["prediction"][key] for key in ("axes", "opponents", "excluded") if key in out["prediction"]}
    meta = race.get("modelMeta")
    if not isinstance(meta, dict):
        if omit_redundant_frames(race):
            out.pop("horseFrames", None)
        return out
    detail = meta.get("indexDetail")
    if not isinstance(detail, dict):
        if omit_redundant_frames(race):
            out.pop("horseFrames", None)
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
    if omit_redundant_frames(race, detail):
        out.pop("horseFrames", None)
    # Horse names are not displayed after the index modal was retired.
    # Keep them for legacy/debut rows whose field size has to be inferred.
    if race.get("horseCount"):
        out.pop("horseNames", None)
    out["modelMeta"] = {"indexDetail": {
        "title": detail.get("title", ""),
        "horseCount": detail.get("horseCount") or race.get("horseCount") or len(detail.get("horses") or []),
        "prediction": {"excluded": (detail.get("prediction") or {}).get("excluded", [])},
        "raceConditions": {key: (detail.get("raceConditions") or {})[key] for key in ("grade", "raceClass") if key in (detail.get("raceConditions") or {})},
    }}
    return out

def compact_payload(data, grades=None, saved=None, audit=None):
    grades = grades or {}
    saved = saved or {}
    days = []
    for day in data["days"]:
        races = []
        for race in day["races"]:
            item = compact_race(race)
            official = lookup(grades, day["date"], race)
            record = saved.get(str(race.get("raceId")), {})
            verified = verified_grade(record, day["date"])
            resolved, disagreements = compare_grade(official, verified, known(race))
            if audit is not None:
                year=day["date"][:4]
                stats=audit["years"].setdefault(year,{"total":0,"known":0,"official":0,"verified":0,"existing":0,"missing":0,"disagreements":0})
                stats["total"]+=1
                stats["known"]+=bool(resolved)
                stats["official" if official else "verified" if verified else "existing" if resolved else "missing"]+=1
                if disagreements:
                    stats["disagreements"]+=1
                    audit["disagreements"].append({"raceId":race.get("raceId"),"date":day["date"],"resolved":resolved,"alternatives":disagreements})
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
    audit={"version":1,"years":{},"disagreements":[]}
    for source, target in sources:
        raw = source.read_bytes()
        compact = compact_payload(json.loads(raw), grades, saved, audit)
        if target.name == "live.json":
            # Both files must describe the same deployment; the browser checks this.
            compact["snapshot"] = hashlib.sha256(
                json.dumps(compact, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            ).hexdigest()[:24]
            days = sorted((d for d in compact["days"] if d["races"]),
                          key=lambda d: d["date"], reverse=True)
            first = [d for d in days if d["date"][:4] == days[0]["date"][:4]][:2] if days else []
            recent = {key: value for key, value in compact.items() if key != "days"}
            recent["days"] = first
            (dest / "recent.json").write_text(
                json.dumps(recent, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
            )
        payload = json.dumps(compact, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        target.write_bytes(payload)
        original_size += len(raw)
        compact_size += len(payload)
    # Detailed source conflicts are diagnostics only; do not alter raw research facts.
    print("GRADE SOURCE AUDIT",json.dumps(audit["years"],ensure_ascii=False))
    if audit["disagreements"]:
        print("GRADE DISAGREEMENTS",json.dumps(audit["disagreements"][:30],ensure_ascii=False))
    print(f"Prediction lists: {len(sources)} files, {original_size:,} -> {compact_size:,} bytes")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    build(parser.parse_args().root)
