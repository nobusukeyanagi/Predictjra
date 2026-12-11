"""Read-only inventory of the committed tree; never deletes data or rewrites Git."""
import json
import subprocess
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIB = 1024 * 1024
WARN_FILE = 80 * MIB
WARN_TREE = 750 * MIB
WARN_RESEARCH = 400 * MIB


def inventory(entries):
    groups = defaultdict(lambda: {"files": 0, "bytes": 0})
    blobs = {}
    largest = []
    rounds = defaultdict(set)
    total = 0
    for name, oid, size in entries:
        total += size
        group = "/".join(name.split("/")[:3 if name.startswith("data/history_cache/") else 2])
        groups[group]["files"] += 1
        groups[group]["bytes"] += size
        blobs.setdefault(oid, size)
        largest.append((size, name))
        prefix = "data/history_cache/continuous_lab/"
        if name.startswith(prefix):
            rest = name[len(prefix):].split("/")
            if len(rest) >= 3 and rest[0] == "rounds":
                rounds["rounds/" + rest[1]].add(rest[-1])
            elif len(rest) >= 4 and rest[0] == "epochs":
                rounds["epochs/" + "/".join(rest[1:3])].add(rest[-1])
    completed = sum("report.json" in names for names in rounds.values())
    research = groups.get("data/history_cache/continuous_lab", {}).get("bytes", 0)
    warnings = []
    if total >= WARN_TREE:
        warnings.append("Tracked tree exceeds 750 MiB")
    if research >= WARN_RESEARCH:
        warnings.append("Research checkpoints exceed 400 MiB")
    for size, name in largest:
        if size >= WARN_FILE:
            warnings.append("File approaches GitHub size limit: " + name)
    return {
        "files": len(largest), "trackedBytes": total,
        "uniqueBlobBytes": sum(blobs.values()),
        "duplicatePathBytes": total - sum(blobs.values()),
        "groups": dict(sorted(groups.items())),
        "largestFiles": [{"path": name, "bytes": size} for size, name in sorted(largest, reverse=True)[:10]],
        "checkpoints": {"roundDirectories": len(rounds), "completed": completed,
                        "withoutReport": len(rounds) - completed},
        "warnings": warnings,
    }


def committed_entries(root):
    raw = subprocess.check_output(["git", "ls-tree", "-r", "-l", "-z", "HEAD"], cwd=root)
    for row in raw.split(b"\0"):
        if not row:
            continue
        meta, name = row.split(b"\t", 1)
        mode, kind, oid, size = meta.decode().split()
        if kind == "blob":
            yield name.decode("utf-8"), oid, int(size)


def main():
    report = inventory(committed_entries(ROOT))
    report["commit"] = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    print("STORAGE AUDIT", json.dumps(report, ensure_ascii=False, sort_keys=True))
    for warning in report["warnings"]:
        print("::warning::" + warning)


if __name__ == "__main__":
    main()
