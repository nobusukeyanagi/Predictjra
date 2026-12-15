#!/usr/bin/env python3
"""Validate all writer scopes, shared push contract, and actual Git conflicts."""
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from request_pages import already_queued

ROOT=Path(__file__).resolve().parents[1]
WORKFLOWS=ROOT/".github/workflows"
HELPER=ROOT/"scripts/push_checkpoint.sh"

def git(cwd,*args,check=True):
    return subprocess.run(["git",*args],cwd=cwd,check=check,text=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE)

def main():
    expected={"update-races":4,"raw-racing":4,"logic-lab":2,"production-replay":1,"research-extension":1,"race-grade":2}
    for name,count in expected.items():
        text=(WORKFLOWS/(name+".yml")).read_text()
        assert text.count("bash scripts/push_checkpoint.sh")==count, name
        assert "cancel-in-progress: false" in text
        assert "git push origin HEAD:main" not in text
    text=(WORKFLOWS/"update-races.yml").read_text()
    assert "group: predictjra-data-writer" in text
    import re
    assert re.findall(r"^\s*- cron: '([^']+)'", text, re.M)==["17 2,10,18 * * *", "17 6 * * 5,6"]
    assert 'MODE=recovery' in text and 'notify_mode=$NOTIFY_MODE' in text
    assert '--mode "$NOTIFY_MODE"' in text and '--date "$NOTIFY_DATE"' in text
    assert "if: steps.changes.outputs.publish == 'true'" in text
    assert "steps.seed.outputs.changed" in text
    assert 'git status --porcelain -- data/races.json data/history_years data/market_history.json)' in text
    assert 'git status --porcelain -- data/races.json data/history_years data/market_history.json data/result_recovery.json)' in text
    for name in ("production-replay", "pages"):
        downstream=(WORKFLOWS/(name+".yml")).read_text()
        assert "01 最新データ取得" not in downstream.split("permissions:",1)[0], name
        assert "request_workflow "+name+".yml" in text, name
    assert 'gh workflow run raw-racing.yml --ref main -f live_update=true -f live_repair="$live"' in text
    assert 'repair_origin=true' in (WORKFLOWS/"raw-racing.yml").read_text()
    assert 'LIVE_UPDATE: ${{ inputs.live_update }}' in (WORKFLOWS/"raw-racing.yml").read_text()
    assert 'source_run_id=$GITHUB_RUN_ID' in text
    assert 'run-id: ${{ inputs.source_run_id }}' in (WORKFLOWS/"pages.yml").read_text()
    assert "inputs.mode != 'rebuild'" in text and "inputs.mode == 'rebuild'" in text
    assert "git add -A -- data/history_cache/manifest.json" in text
    assert "cp scripts/prediction_logic_candidate.py scripts/prediction_logic_production.py" not in text
    assert not (WORKFLOWS/"rebuild-history.yml").exists()
    assert not (WORKFLOWS/"raw-racing-research.yml").exists()
    grade=(WORKFLOWS/"raw-racing.yml").read_text()
    assert "exclude-debut:" in grade and "group: predictjra-data-writer" in grade
    assert "node scripts/normalize_debut_races.cjs . ." in grade
    helper=HELPER.read_text()
    assert "git push origin HEAD:main" in helper
    assert "git rebase --no-autostash origin/main" in helper
    assert "git rebase --abort" in helper
    assert "--force" not in helper and "git add" not in helper
    def row(status,event="workflow_dispatch",branch="main"):
        return {"status":status,"event":event,"head_branch":branch}
    assert already_queued([row("queued")])
    assert already_queued([row("pending","push")])
    assert not already_queued([row("in_progress"),row("completed"),row("queued","workflow_run"),row("queued",branch="other")])
    assert not already_queued([])
    # Exercise successful rebase and genuine conflict with an isolated bare repo.
    with TemporaryDirectory() as tmp:
        root=Path(tmp);remote=root/"remote.git";left=root/"left";right=root/"right"
        git(root,"init","--bare","--initial-branch=main",str(remote))
        git(root,"clone",str(remote),str(left))
        for folder in (left,):
            git(folder,"config","user.name","Test")
            git(folder,"config","user.email","test@example.invalid")
        (left/"shared").write_text("original\n")
        git(left,"add","shared");git(left,"commit","-m","initial");git(left,"push","origin","main")
        git(root,"clone",str(remote),str(right))
        git(right,"config","user.name","Test");git(right,"config","user.email","test@example.invalid")
        (right/"right.txt").write_text("right");git(right,"add","right.txt");git(right,"commit","-m","right")
        (left/"left.txt").write_text("left");git(left,"add","left.txt");git(left,"commit","-m","left");git(left,"push","origin","main")
        env={**os.environ,"PREDICTJRA_PUSH_TEST":"1"}
        def push(folder):
            return subprocess.run(["bash",str(HELPER)],cwd=folder,env=env,capture_output=True,text=True)
        p=push(right);assert p.returncode==0,p.stdout+p.stderr
        assert (right/"left.txt").read_text()=="left"
        git(left,"pull","--ff-only")
        (right/"shared").write_text("right\n");git(right,"add","shared");git(right,"commit","-m","right conflict")
        local=git(right,"rev-parse","HEAD").stdout.strip()
        (left/"shared").write_text("left\n");git(left,"add","shared");git(left,"commit","-m","left conflict");git(left,"push","origin","main")
        p=push(right);assert p.returncode!=0
        assert git(right,"rev-parse","HEAD").stdout.strip()==local
        assert git(remote,"show","main:shared").stdout=="left\n"
        assert (right/"shared").read_text()=="right\n"
    print("PASS six writers, queued-publication coalescing, actual concurrent Git rebase and conflict preservation")

if __name__=="__main__":
    main()
