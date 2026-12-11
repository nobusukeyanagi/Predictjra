"""Storage inventory counts logical paths separately from Git blob contents."""
from storage_audit import inventory, WARN_FILE, WARN_TREE, WARN_RESEARCH

prefix = "data/history_cache/continuous_lab/"
rows = [
    (prefix+"rounds/1/report.json", "a", 100),
    (prefix+"latest.json", "a", 100),
    (prefix+"rounds/2/plan.json", "b", 200),
    (prefix+"epochs/1/0/report.json", "c", 300),
    ("data/races.json", "d", WARN_FILE),
    ("data/history_years/2022-01.json", "e", WARN_TREE),
    (prefix+"rounds/2/2022.json", "f", WARN_RESEARCH),
]
report = inventory(rows)
assert report["files"] == len(rows)
assert report["duplicatePathBytes"] == 100
assert report["trackedBytes"] - report["uniqueBlobBytes"] == 100
assert report["checkpoints"] == {"roundDirectories": 3, "completed": 2, "withoutReport": 1}
assert any("750 MiB" in w for w in report["warnings"])
assert any("400 MiB" in w for w in report["warnings"])
assert any("data/races.json" in w for w in report["warnings"])
assert inventory([])["warnings"] == []
print("PASS storage inventory, shared blobs, checkpoint classification and capacity warnings")
