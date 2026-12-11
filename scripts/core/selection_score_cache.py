"""Optional annual walk-forward score cache, not a research checkpoint.

Only result-independent scores are stored. A cache can be deleted at any time.
No serialized executable models are loaded. A hit requires exact runtime,
annual input, family set, schedule and ordered race coverage.
"""
import gzip
import hashlib
import json
import os
from pathlib import Path
from core.json_io import atomic_write_bytes

VERSION = 1
MAX_FILES = 8
MAX_COMPRESSED_BYTES = 64 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 256 * 1024 * 1024


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def cache_key(days, year, families, runtime, min_train, refit_dates):
    return digest({"version": VERSION, "input": digest(days), "year": year,
                   "families": sorted(set(families)), "runtime": runtime,
                   "minTrain": min_train, "refitDates": refit_dates})


def load_scores(directory, key, expected, families):
    path = directory / (key + ".json.gz")
    try:
        if path.stat().st_size > MAX_COMPRESSED_BYTES:
            return None
        with gzip.open(path, "rb") as handle:
            payload = handle.read(MAX_UNCOMPRESSED_BYTES + 1)
        if len(payload) > MAX_UNCOMPRESSED_BYTES:
            return None
        wrapper = json.loads(payload)
        rows = wrapper["rows"]
        if wrapper["version"] != VERSION or wrapper["key"] != key or wrapper["digest"] != digest(rows):
            return None
        if [(r["date"], r["id"]) for r in rows] != expected:
            return None
        required = set(families)
        for row in rows:
            scores = row["scores"]
            if not required <= set(scores):
                return None
            for family in required:
                horses = scores[family]
                if not horses or any(h.get("is_winner") or h.get("is_top3") or h.get("win_payout") or h.get("win_payout_multiple") for h in horses):
                    return None
        return rows
    except (OSError, EOFError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return None


def save_scores(directory, key, rows):
    try:
        payload = canonical({"version": VERSION, "key": key, "digest": digest(rows), "rows": rows})
        if len(payload) > MAX_UNCOMPRESSED_BYTES:
            return False
        compressed = gzip.compress(payload, compresslevel=3, mtime=0)
        if len(compressed) > MAX_COMPRESSED_BYTES:
            return False
        path = directory / (key + ".json.gz")
        atomic_write_bytes(path, compressed)
        old = sorted(directory.glob("*.json.gz"), key=lambda p: p.stat().st_mtime_ns, reverse=True)
        for p in old[MAX_FILES:]:
            p.unlink(missing_ok=True)
        marker = os.environ.get("GITHUB_OUTPUT")
        if marker:
            # The workflow only writes a new cache archive after a cache miss
            # that successfully produced an annual score file.
            with open(marker, "a", encoding="utf-8") as handle:
                handle.write("score_cache_updated=true\n")
        return True
    except (OSError, TypeError, ValueError, OverflowError):
        return False


def cache_directory(root):
    return root / ".ci-research-scores"
