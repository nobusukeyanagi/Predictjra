"""Regression checks for semantic publication and workflow recovery."""
from workflow_publication import changed
from pathlib import Path
from copy import deepcopy

old = {"publishedAt":"a","checkpointAt":"b","round":1,
       "rawRacing":{"coverage":{"updatedAt":"a","retry":{"readyRaces":1},"years":{"2022":{"complete":1}},"fingerprint":"x"}}}
new = deepcopy(old)
new["publishedAt"] = "c"
new["checkpointAt"] = "d"
new["rawRacing"]["coverage"]["updatedAt"] = "e"
new["rawRacing"]["coverage"]["retry"]["readyRaces"] = 0
assert not changed(old,new)
new["rawRacing"]["coverage"]["fingerprint"] = "y"
assert changed(old,new)
new = deepcopy(old)
new["round"] = 2
assert changed(old,new)
root = Path(__file__).resolve().parents[1]
for name, minute in (("raw-racing",17),("logic-lab",23)):
    text = (root/".github"/"workflows"/(name+".yml")).read_text()
    assert f"'{minute} */6 * * *'" in text
    assert "failure_streak" in text
    assert "workflow_publication.py" in text
    assert "cache: pip" in text
    assert "actions/cache/restore@v5" in text
    assert "actions/cache/save@v5" in text
print("PASS semantic dashboard publication and bounded recovery contracts")
