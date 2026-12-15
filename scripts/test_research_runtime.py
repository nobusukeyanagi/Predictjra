"""New research runtime contract detects changes without touching real data."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import subprocess
from core.research_runtime import identity, verify, verify_plan
from core.prediction_fingerprint import PredictionFingerprint

with TemporaryDirectory() as tmp:
    root=Path(tmp)
    subprocess.run(["git","init","-q"],cwd=root,check=True)
    (root/"scripts").mkdir()
    (root/"scripts/engine.py").write_text("original")
    (root/"scripts/test_engine.py").write_text("test")
    (root/"requirements.txt").write_text("example==1")
    subprocess.run(["git","add","."],cwd=root,check=True)
    expected=identity(root)
    plan={"researchManifest":{"version":2,"runtime":expected}}
    verify_plan(plan,root)
    (root/"scripts/test_engine.py").write_text("updated test")
    verify_plan(plan,root)
    (root/"scripts/engine.py").write_text("updated engine")
    try:verify_plan(plan,root)
    except RuntimeError:pass
    else:raise AssertionError("Changed research code accepted")
    (root/"scripts/engine.py").write_text("original")
    with patch.dict("os.environ",{"OMP_NUM_THREADS":"99"}):
        try:verify_plan(plan,root)
        except RuntimeError:pass
        else:raise AssertionError("Changed thread configuration accepted")
    verify_plan({"researchManifest":{"version":1}},root)
    try:verify(expected,{**expected,"packages":{}})
    except RuntimeError:pass
    else:raise AssertionError("Changed dependency versions accepted")

f=PredictionFingerprint()
f.add("2026-01-01","a",{"axes":[1,2],"opponents":[3],"excluded":[4]})
g=PredictionFingerprint()
g.add("2026-01-01","a",{"axes":[2,1],"opponents":[3],"excluded":[4]})
assert f.value()["races"]==1 and f.value()!=g.value()
print("PASS frozen runtime, dependency and ordered prediction identity")


# The numerical runtime must be reproducibly installable by all compute jobs.
# Keep the lock in requirements.txt, not a second version table.
from core.research_runtime import PACKAGES
from importlib.metadata import version
import re
import sys
root=Path(__file__).resolve().parents[1]
requirements=dict(re.findall(r"^([a-zA-Z0-9_-]+)==([^\s#]+)$",(root/"requirements.txt").read_text(),re.M))
for name in PACKAGES:
    assert name in requirements, "Unpinned numerical dependency: "+name
    if __import__("os").environ.get("GITHUB_ACTIONS")=="true":
        assert version(name)==requirements[name], (name,version(name),requirements[name])
workflows=("renewal-operational","production-replay","update-races","raw-racing","maintenance")
versions=set()
for name in workflows:
    text=(root/".github/workflows"/(name+".yml")).read_text()
    values=re.findall(r"python-version:\s*'([0-9]+\.[0-9]+\.[0-9]+)'",text)
    assert values and len(values)==text.count("python-version:"),name
    versions.update(values)
    assert "pip install -r requirements.txt" in text,name
assert len(versions)==1,versions
if __import__("os").environ.get("GITHUB_ACTIONS")=="true":
    assert sys.version.split()[0] in versions
print("PASS exact Python and numerical dependency pins shared by five compute workflows")
