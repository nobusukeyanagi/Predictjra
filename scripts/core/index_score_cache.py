"""Bounded, non-executable cache of chronological index-model scores."""
import gzip
import hashlib
import json
import math
import os
import subprocess
from core.json_io import atomic_write_bytes
from core.selection_score_cache import canonical, digest

VERSION = 1
MAX_FILES = 8
MAX_COMPRESSED = 64 * 1024 * 1024
MAX_RAW = 256 * 1024 * 1024


def raw_snapshot_identity(root, commit, include_grades=False):
    # Git tree objects preserve the actual bytes and ordering of source rows.
    # Ignore unrelated checkpoint commits, not changes to raw/extension inputs.
    paths=["data/history_cache/raw_racing/days","data/history_cache/research_extension"]
    if include_grades:
        paths.extend(f"data/history_cache/race_grades/{y}.json" for y in range(2000,2100))
    data = subprocess.check_output(["git","ls-tree",commit,"--",*paths],cwd=root)
    return hashlib.sha256(data).hexdigest()


def effective_model_config(config):
    """Omit only settings proven unused by walk_forward_index_scores."""
    model = {k: v for k, v in config.items() if k != "minWinRatio"}
    algorithm=model.get("algorithm","histogram")
    if algorithm=="histogram":model.pop("algorithm",None)
    elif algorithm=="logistic":
        model.pop("leaves",None);model.pop("iterations",None)
    elif algorithm=="extra-trees":model.pop("regularization",None);model.pop("iterations",None)  # all configured iterations exceed 48
    source = model.get("source", "raw")
    if source in ("raw", "existing"):
        model.pop("index", None)
    if source in ("existing", "recalculated", "index-blend"):
        model.pop("featureMode", None)
    return model


def effective_index_identifier(spec):
    return digest({"family": "expanded", "model": effective_model_config(spec["config"]),
                   "policy": spec["policy"]})


def cache_key(days, config, raw_identity, runtime, min_train):
    model = effective_model_config(config)
    return digest({"version": VERSION, "days": digest(days), "model": model,
                   "raw": raw_identity, "runtime": runtime, "minTrain": min_train})


def validate_rows(rows, expected):
    if not isinstance(rows, list) or len(rows) != len(expected):
        return False
    for row, (day, rid, horses) in zip(rows, expected, strict=True):
        if set(row) != {"date", "id", "horses", "rawHistoryRunners", "probabilities"}:
            return False
        if (row["date"], row["id"], row["horses"]) != (day, rid, horses):
            return False
        count = row["rawHistoryRunners"]
        if type(count) is not int or not 0 <= count <= len(horses):
            return False
        scores = row["probabilities"]
        if scores is None:
            continue
        if not isinstance(scores, list) or len(scores) != 3:
            return False
        for vector in scores:
            if not isinstance(vector, list) or len(vector) != len(horses):
                return False
            if any(type(x) not in (float, int) or not math.isfinite(x) or not 0 <= x <= 1 for x in vector):
                return False
    return True


def load_scores(directory, key, expected):
    path = directory / (key + ".json.gz")
    try:
        if path.stat().st_size > MAX_COMPRESSED:
            return None
        with gzip.open(path, "rb") as stream:
            data = stream.read(MAX_RAW + 1)
        if len(data) > MAX_RAW:
            return None
        item = json.loads(data)
        rows = item["rows"]
        if item["version"] != VERSION or item["key"] != key or item["digest"] != digest(rows):
            return None
        return rows if validate_rows(rows, expected) else None
    except (OSError, EOFError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return None


def save_scores(directory, key, rows, expected):
    try:
        if not validate_rows(rows, expected):
            return False
        data = canonical({"version": VERSION, "key": key, "digest": digest(rows), "rows": rows})
        if len(data) > MAX_RAW:
            return False
        compressed = gzip.compress(data, compresslevel=3, mtime=0)
        if len(compressed) > MAX_COMPRESSED:
            return False
        atomic_write_bytes(directory / (key + ".json.gz"), compressed)
        files = sorted(directory.glob("*.json.gz"), key=lambda p: p.stat().st_mtime_ns, reverse=True)
        for path in files[MAX_FILES:]:
            path.unlink(missing_ok=True)
        if os.environ.get("GITHUB_OUTPUT"):
            with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as handle:
                handle.write("index_cache_updated=true\n")
        return True
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        return False
