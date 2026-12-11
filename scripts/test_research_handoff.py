"""Isolated Git drill: old source can finish; new rounds use main."""
import json, subprocess, shutil
from pathlib import Path
from tempfile import TemporaryDirectory
runner=Path(__file__).resolve().parent/"run_research_slice.sh"
with TemporaryDirectory() as temp:
    root=Path(temp)
    def git(*args):return subprocess.check_output(["git",*args],cwd=root,text=True).strip()
    git("init","-q");git("config","user.name","Test");git("config","user.email","test@example.invalid")
    (root/"scripts").mkdir();(root/"requirements.txt").write_text("")
    code=root/"scripts/continuous_lab.py"
    code.write_text("from pathlib import Path\nPath('data/marker').write_text('old')\n")
    git("add",".");git("commit","-qm","old");old=git("rev-parse","HEAD")
    code.write_text("from pathlib import Path\nPath('data/marker').write_text('new')\n")
    shutil.copyfile(runner,root/"scripts/run_research_slice.sh")
    (root/"scripts/core").mkdir();(root/"scripts/core/new.py").write_text("new=True\n")
    git("add",".");git("commit","-qm","new");head=git("rev-parse","HEAD")
    store=root/"data/history_cache/continuous_lab";p=store/"rounds/178/plan.json";p.parent.mkdir(parents=True)
    (store/"state.json").write_text(json.dumps({"round":178}))
    p.write_text(json.dumps({"researchManifest":{"version":2,"codeCommit":old}}))
    subprocess.run(["bash",str(root/"scripts/run_research_slice.sh")],cwd=root,check=True)
    assert (root/"data/marker").read_text()=="old" and git("rev-parse","HEAD")==head
    assert not git("diff","--name-only") and not git("diff","--cached","--name-only")
    assert (root/"scripts/core/new.py").exists()
    p.unlink()
    subprocess.run(["bash",str(root/"scripts/run_research_slice.sh")],cwd=root,check=True)
    assert (root/"data/marker").read_text()=="new"
print("PASS isolated frozen-source round handoff without modifying main")
