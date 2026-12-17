#!/usr/bin/env python3
"""Reuse only independently replayed incumbent results on identical inputs.

No scoring code or frozen-plan/runtime schema changes. A cached control is
rebound to the current plan only after proving the exact input identities,
validating its original control, and running the existing current control check.
The selected candidate still receives a fresh independent replay.
"""
import os
import subprocess
import sys
from pathlib import Path
from copy import deepcopy
from tempfile import TemporaryDirectory
from time import perf_counter

ROOT=Path(__file__).resolve().parents[2]
CACHE=ROOT/".ci-renewal-control"/"control.json.gz"
SOURCE_PATHS=("data/races.json","data/history_years","data/history_cache/research_extension")
RAW_PATHS=("data/history_cache/raw_racing/days","data/history_cache/research_extension","data/history_cache/race_grades")

def tree_identity(commit,paths):
    from hashlib import sha256
    return sha256(subprocess.check_output(["git","ls-tree",commit,"--",*paths],cwd=ROOT)).hexdigest()

def scope_key(plan,event):
    from core.renewal_layout import fingerprint
    return "renewal-incumbent-v1-"+fingerprint({
        "runtime":plan["runtime"],"event":event,"years":plan["years"],
        "source":tree_identity(plan["sourceCommit"],SOURCE_PATHS),
        "raw":tree_identity(plan["rawCommit"],RAW_PATHS)})

def current_context(n):
    import renewal_operational as op
    state=op.guard()
    if state is None or state["round"]!=n:raise RuntimeError("operational research paused or advanced")
    plan=op.Session(op.directory(n)).plan
    if plan["runtime"]!=op.identity(ROOT):raise ValueError("control runtime mismatch")
    current=op.read_json(op.STORE/"promotion"/"production.json")["events"][-1]
    if current!=plan["incumbentEvent"]:raise ValueError("adopted theory changed")
    return op,plan,current

def rebind(op,plan,event,key,stored):
    # The archive contains the original plan provenance, not just its score.
    original=stored["original"]
    if stored["key"]!=key or original["runtime"]!=plan["runtime"] or original["years"]!=plan["years"]:
        raise ValueError("incumbent cache scope mismatch")
    if scope_key(original,event)!=key or scope_key(plan,event)!=key:
        raise ValueError("incumbent source tree changed")
    env=stored["envelope"]
    control=op.check_control(original,event,env)
    control=deepcopy(control)
    control["sourceCommit"]=plan["sourceCommit"]
    control["rawCommit"]=plan["rawCommit"]
    rebound={"planIdentity":plan["identity"],"runtime":plan["runtime"],"control":control}
    op.check_control(plan,event,rebound)
    return rebound

def compute(n,output,key):
    op,plan,event=current_context(n)
    start=perf_counter()
    if scope_key(plan,event)!=key:
        print("INCUMBENT CACHE scope changed; replaying",flush=True)
        op.compute_control(n,output)
        return
    try:
        env=rebind(op,plan,event,key,op.read_envelope(CACHE))
    except (OSError,EOFError,ValueError,TypeError,KeyError,AttributeError,subprocess.SubprocessError) as exc:
        print("INCUMBENT CACHE MISS",type(exc).__name__,flush=True)
    else:
        op.write_envelope(output,env)
        print("INCUMBENT CACHE HIT",round(perf_counter()-start,3),"seconds",flush=True)
        return
    op.compute_control(n,output)
    try:
        env=op.read_envelope(output)
        op.check_control(plan,event,env)
        original={k:plan[k] for k in ("identity","runtime","years","sourceCommit","rawCommit")}
        op.write_envelope(CACHE,{"key":key,"original":original,"envelope":env})
        with open(os.environ["GITHUB_OUTPUT"],"a",encoding="utf-8") as f:f.write("computed=true\n")
    except (OSError,EOFError,ValueError,TypeError,KeyError,AttributeError) as exc:
        print("INCUMBENT CACHE save skipped",type(exc).__name__,flush=True)

def self_test():
    from unittest.mock import patch
    from types import SimpleNamespace
    p={"identity":"new","runtime":{"code":"same"},"years":[2020,2025],"sourceCommit":"b","rawCommit":"d"}
    old={**p,"identity":"old","sourceCommit":"a","rawCommit":"c"}
    event={"id":"inc"}
    def check(plan,event,env):
        c=env["control"]
        if env["planIdentity"]!=plan["identity"] or env["runtime"]!=plan["runtime"] or c["sourceCommit"]!=plan["sourceCommit"] or c["rawCommit"]!=plan["rawCommit"] or c["id"]!=event["id"]:
            raise ValueError("invalid control")
        return c
    op=SimpleNamespace(check_control=check)
    stored={"key":"same","original":old,"envelope":{"planIdentity":"old","runtime":p["runtime"],"control":{"sourceCommit":"a","rawCommit":"c","id":"inc","yearly":{"2020":{"n":1}}}}}
    with patch.object(sys.modules[__name__],"scope_key",return_value="same"):
        out=rebind(op,p,event,"same",stored)
        assert out["planIdentity"]=="new" and out["control"]["sourceCommit"]=="b" and out["control"]["yearly"]==stored["envelope"]["control"]["yearly"]
        assert stored["envelope"]["control"]["sourceCommit"]=="a"
        for bad in ({**stored,"key":"other"},{**stored,"original":{**old,"runtime":{"code":"different"}}}):
            try:rebind(op,p,event,"same",bad)
            except ValueError:pass
            else:raise AssertionError("stale incumbent accepted")
    with patch.object(sys.modules[__name__],"scope_key",side_effect=["changed","same"]):
        try:rebind(op,p,event,"same",stored)
        except ValueError:pass
        else:raise AssertionError("changed source accepted")
    print("PASS incumbent cache provenance and invalidation")

if __name__=="__main__":
    mode=sys.argv[1]
    if mode=="self-test":self_test()
    elif mode=="scope":
        _,plan,event=current_context(int(sys.argv[2]))
        with open(os.environ["GITHUB_OUTPUT"],"a",encoding="utf-8") as f:f.write("key="+scope_key(plan,event)+"\n")
    elif mode=="compute":compute(int(sys.argv[2]),Path(sys.argv[3]),sys.argv[4])
    else:raise ValueError("unknown mode")
