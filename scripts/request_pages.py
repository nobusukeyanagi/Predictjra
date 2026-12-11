"""Coalesce only redundant automatic Pages requests, not active deployments."""
import json
import os
import subprocess
import time

PENDING={"queued","pending","requested","waiting"}

def already_queued(runs):
    return any(r.get("head_branch")=="main" and r.get("status") in PENDING
               and r.get("event") in ("workflow_dispatch","push") for r in runs)

def main():
    repo=os.environ.get("GH_REPO") or os.environ["GITHUB_REPOSITORY"]
    try:
        result=subprocess.check_output(["gh","api",f"repos/{repo}/actions/workflows/pages.yml/runs?branch=main&per_page=20"],text=True,timeout=15)
        if already_queued(json.loads(result)["workflow_runs"]):
            print("Pages build already queued; it will check out latest main.")
            return 0
    except Exception as exc:
        # Unavailable metadata must not suppress a needed publication.
        print("::warning::Cannot check pending Pages requests; dispatching:",type(exc).__name__)
    for n in range(1,4):
        try:
            subprocess.run(["gh","workflow","run","pages.yml","--ref","main"],check=True,timeout=30)
            return 0
        except (subprocess.CalledProcessError,subprocess.TimeoutExpired):
            if n<3:time.sleep(n*5)
    return 1

if __name__=="__main__":
    raise SystemExit(main())
