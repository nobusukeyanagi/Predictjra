#!/usr/bin/env bash
# New plans use main. Started plans execute the exact source commit they froze.
# Only checkpoint data and reusable caches are shared; the main checkout and
# Git index remain untouched, including when the old action fails.
set -euo pipefail
python -u - "$@" <<'PY'
import json, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path
root=Path.cwd().resolve()
store=root/"data/history_cache/continuous_lab"
state=json.loads((store/"state.json").read_text()) if (store/"state.json").exists() else {}
round_no=state.get("round")
path=store/(state.get("legacyPath") or ("rounds/"+str(round_no)))/"plan.json"
if "epoch" in state and not state.get("legacyPath"):
    path=store/"epochs"/str(state["epoch"])/str(round_no)/"plan.json"
plan=json.loads(path.read_text()) if path.exists() else {}
manifest=plan.get("researchManifest") or {}
frozen=manifest.get("codeCommit") if manifest.get("version",1)>=2 else None
requested=tuple(sys.argv[1:])
head=subprocess.check_output(["git","rev-parse","HEAD"],cwd=root,text=True).strip()
def run(where, args=()):
    env=os.environ.copy()
    env.pop("PYTHONPATH",None)
    env["PYTHONDONTWRITEBYTECODE"]="1"
    script="scripts/parallel_research.py" if args and args[0].startswith("--parallel-") else "scripts/continuous_lab.py"
    subprocess.run([sys.executable,"-u",script,*args],cwd=where,env=env,check=True)
def frozen_run(frozen,args=()):
    if frozen==head:
        run(root,args)
        return
    if not re.fullmatch(r"[a-f0-9]{40}",str(frozen)):
        raise RuntimeError("Invalid frozen round source")
    print("FROZEN ROUND HANDOFF",round_no,frozen,"main",head,flush=True)
    with tempfile.TemporaryDirectory(prefix="predictjra-round-") as temp:
        work=Path(temp)/"source"
        subprocess.run(["git","worktree","add","--detach","--no-checkout",str(work),frozen],cwd=root,check=True)
        try:
            subprocess.run(["git","read-tree","HEAD"],cwd=work,check=True)
            names=subprocess.check_output(["git","ls-files","-z"],cwd=work).split(b"\0")
            sources=[n for n in names if n and (n.startswith(b"scripts/") or n==b"requirements.txt" or (b"/" not in n and n.endswith(b".py")))]
            subprocess.run(["git","checkout-index","-z","--stdin"],cwd=work,input=b"\0".join(sources)+b"\0",check=True)
            # Maintenance is an operational switch, not part of frozen Python.
            maintenance=root/"scripts/research_maintenance.json"
            if maintenance.exists():
                shutil.copyfile(maintenance,work/"scripts/research_maintenance.json")
            for name in ("data",".ci-research-scores",".ci-index-scores"):
                source=root/name
                source.mkdir(exist_ok=True)
                (work/name).symlink_to(source,target_is_directory=True)
            run(work,args)
        finally:
            subprocess.run(["git","worktree","remove","--force",str(work)],cwd=root,check=True)
if frozen:
    args=requested
    if requested and requested[0].startswith("--parallel-"):
        supported=subprocess.run(["git","cat-file","-e",frozen+":scripts/parallel_research.py"],cwd=root,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode==0
        if not supported:
            if requested!=("--parallel-prepare",):
                raise RuntimeError("Parallel task cannot use a legacy frozen plan")
            print("LEGACY ROUND: complete using original sequential runtime",flush=True)
            args=()
    frozen_run(frozen,args)
else:
    # If a prior round advanced its state before its final gate succeeded,
    # finish that gate under the report's own runtime before making a new plan.
    latest_path=store/"latest.json"
    if latest_path.exists():
        latest=json.loads(latest_path.read_text())
        previous=(latest.get("researchManifest") or {}).get("codeCommit")
        decision_path=store/"promotion"/"decisions"/(str(latest.get("round"))+".json")
        decision=json.loads(decision_path.read_text()) if decision_path.exists() else {}
        if previous and previous!=head and decision.get("status") in (None,"pending","comparison_pending","implementation_pending"):
            frozen_run(previous,("--adoption-only",))
    run(root,requested)
PY
