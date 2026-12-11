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
