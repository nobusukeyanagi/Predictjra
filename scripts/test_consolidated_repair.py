"""Validate the staged consolidated workflow without invoking a writer."""
from pathlib import Path
import yaml
ROOT=Path(__file__).resolve().parents[1]
workflow=yaml.safe_load((ROOT/".github/workflows/raw-racing.yml").read_text())
jobs=workflow["jobs"]
assert set(jobs)=={"raw","continue","grades","exclude-debut","health","fixed-period-repair"}
assert jobs["exclude-debut"]["needs"]=="grades"
assert jobs["exclude-debut"]["concurrency"]["group"]=="predictjra-data-writer"
assert "needs" not in jobs["raw"] and "needs" not in jobs["grades"] and "needs" not in jobs["fixed-period-repair"]
assert "research_extension.py --repair-active" in str(jobs["fixed-period-repair"])
assert "17,47 * * * *" in str(workflow.get("on",workflow.get(True)))
print("PASS consolidated parallel data repair jobs")
