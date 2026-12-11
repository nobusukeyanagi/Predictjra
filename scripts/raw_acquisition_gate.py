"""Cheap, fail-open acquisition gate; no third-party packages or network needed."""
import hashlib
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COVERAGE = ROOT / "data/history_cache/raw_racing/coverage.json"

def source_revision():
    """Track immutable Git objects for all acquisition inputs, not research output."""
    try:
        def tree(*args):
            return subprocess.check_output(["git", "ls-tree", *args], cwd=ROOT, text=True)
        public = tree("HEAD", "--", "data/history_years", "data/races.json", "data/history_cache/research_extension/index.json", "scripts/jra/official_raw_corrections.json")
        cache = tree("HEAD:data/history_cache")
        relevant = [line for line in cache.splitlines() if
                    line.partition("\t")[2] in ("manifest.json", "backfill") or
                    line.partition("\t")[2].startswith("history-source.tar.gz")]
        return hashlib.sha256((public + "\n".join(relevant)).encode()).hexdigest()
    except (OSError, subprocess.CalledProcessError):
        return None

def needs_collection(coverage, revision, at):
    """Do not skip new source data, unknown/invalid state, or eligible races."""
    try:
        if not revision or coverage.get("inputRevision") != revision:
            return True
        retry = coverage["retry"]
        pending, ready = retry["pendingRaces"], retry["readyRaces"]
        if type(pending) is not int or type(ready) is not int or not 0 <= ready <= pending:
            return True
        if pending == 0:
            return bool(coverage.get("missingFields") or coverage.get("conflictingRaces"))
        if ready:
            return True
        due = datetime.fromisoformat(retry["nextRetryAt"])
        return due <= at
    except (AttributeError, KeyError, TypeError, ValueError):
        return True

if __name__ == "__main__":
    try:
        coverage = json.loads(COVERAGE.read_text(encoding="utf-8"))
        needed = needs_collection(coverage, source_revision(), datetime.now(timezone.utc))
    except (OSError, ValueError):
        needed = True
    print("true" if needed else "false")
