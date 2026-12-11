"""Fail closed on unexpected files or internal production provenance in Pages."""
import argparse
import json
import re
from pathlib import Path

ROOT_FILES = {
    "index.html", "app.js", "styles.css", "logic-lab.html", "logic-lab.js",
    "logic-lab.css", "favicon.ico", "favicon.png", "favicon.svg",
    "apple-touch-icon.png", "CNAME", ".nojekyll", "assets/prediction-core.js",
    "data/races.json", "data/history_years/index.json", "data/logic-lab.json",
    "data/race_lists/live.json", "data/race_lists/recent.json",
    "data/race_lists/catalogue.json",
}
DATA_FILE = re.compile(r"data/(?:history_years|race_lists)/\d{4}-\d{2}\.json|data/race_lists/shards/\d{4}-\d{2}-[a-f0-9]{24}\.json")
IMAGE_FILE = re.compile(r"images/(?:[\w.-]+/)*[\w.-]+\.(?:png|jpg|jpeg|svg|webp|gif|ico)", re.I)
EVENT_FIELDS = {"id", "eventId", "event", "effectiveDate", "createdAt", "theoryNumber", "totalScore", "reason"}
REPLAY_FIELDS = {"version", "eventId", "id", "theoryNumber", "snapshotId"}


def audit(root):
    files = []
    for path in root.rglob("*"):
        if path.is_symlink():
            raise ValueError(f"Unexpected public symlink: {path}")
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        if rel not in ROOT_FILES and not DATA_FILE.fullmatch(rel) and not IMAGE_FILE.fullmatch(rel):
            raise ValueError(f"Unexpected public file: {rel}")
        files.append(path)
    d = json.loads((root/"data/logic-lab.json").read_text(encoding="utf-8"))
    production = d.get("production", {})
    for event in production.get("events", []):
        if set(event) - EVENT_FIELDS or set(event.get("reason", {})) - {"round", "eventId"}:
            raise ValueError("Internal adoption event fields in public dashboard")
    if set(production.get("replay") or {}) - REPLAY_FIELDS:
        raise ValueError("Internal replay manifest fields in public dashboard")
    size = sum(p.stat().st_size for p in files)
    initial = sum((root/"data/race_lists"/name).stat().st_size for name in ("recent.json","catalogue.json"))
    legacy = sum(p.stat().st_size for p in files if p.relative_to(root).as_posix()=="data/races.json" or p.relative_to(root).as_posix().startswith("data/history_years/"))
    print("PUBLIC ARTIFACT AUDIT", json.dumps({"files":len(files),"bytes":size,"initialRaceListBytes":initial,"legacyOriginalBytes":legacy,"verified":True}))
    if size >= 200*1024*1024:
        print("::warning::Public artifact exceeds provisional 200 MiB budget")
    if initial >= 256*1024:
        print("::warning::Initial race lists exceed provisional 256 KiB budget")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    audit(parser.parse_args().root)
