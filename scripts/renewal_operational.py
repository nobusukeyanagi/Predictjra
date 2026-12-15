"""Staged operational renewal coordinator.

Requires an explicit readiness flag AND an unpaused round. Until public and
promotion integration has been verified, the workflow is deliberately locked.
No writes to canonical report, latest, production or next-round pointer.
"""
import argparse,json,os,re,subprocess
from pathlib import Path
from core.renewal_session import Session,prepare_inputs,incumbent_control,check_worker
from core.renewal_round import make_plan,read_envelope,write_envelope
from core.renewal_layout import fingerprint
from core.research_runtime import identity
from core.json_io import read_json
from research_maintenance import paused

ROOT=Path(__file__).resolve().parents[1]
STORE=ROOT/"data/history_cache/continuous_lab"
MAX_CACHE_BYTES=192*1024*1024

def allowed(state,config):
    n=state["round"]
    limit=config.get("pauseAfterRound")
    return type(n) is int and n>=201 and config.get("renewalOperationalReady") is True and (limit is None or (type(limit) is int and n<=limit))

def guard():
    state=read_json(STORE/"state.json")
    cfg=read_json(ROOT/"scripts/research_maintenance.json")
    if not allowed(state,cfg) or paused(state,ROOT):
        return None
    return state

def out(k,v):
    with open(os.environ["GITHUB_OUTPUT"],"a",encoding="utf-8") as f:f.write(k+"="+str(v)+"\n")

def directory(n):
    return STORE/"renewal_sessions"/str(n)

def prepare():
    s=guard()
    if s is None:
        out("enabled","false")
        print("RENEWAL MAINTENANCE HOLD: no operational plan created",flush=True)
        return
    import continuous_lab as lab
    n=s["round"];d=directory(n)
    if (d/"plan.json.gz").exists():session=Session(d)
    else:
        initial=read_json(STORE/"renewal_initial_parents.json")
        previous=read_envelope(directory(n-1)/"boundary.json.gz") if n>201 else None
        args=prepare_inputs(n,initial,previous)
        current=read_json(STORE/"promotion"/"production.json")["events"][-1]
        # Historical generations are excluded by actual model/rule identity.
        seen_models=set(initial["evidenceDigests"]);seen_theories=set()
        for k in range(201,n):
            past=Session(directory(k)).plan
            seen_models.update(past["tasks"])
            seen_theories.update(t["id"] for task in past["tasks"].values() for t in task["theories"])
        data=lab.prepare_round(s,lab.live_data())
        commit=lab.head()
        plan=make_plan(n,source_commit=data["sourceCommit"],raw_commit=commit,years=data["years"],
                       runtime=identity(ROOT),seen_models=seen_models,seen_theories=seen_theories,**args)
        plan["codeCommit"]=commit
        plan["incumbentEvent"]=current
        plan["identity"]=fingerprint({k:v for k,v in plan.items() if k!="identity"})
        session=Session(d,plan)
    plan=session.plan
    if plan["round"]!=n or plan["runtime"]!=identity(ROOT):
        raise ValueError("frozen operational plan requires exact source runtime")
    current=read_json(STORE/"promotion"/"production.json")["events"][-1]
    if current!=plan["incumbentEvent"]:raise ValueError("incumbent changed inside immutable plan")
    # Model outputs are restored by exact plan-key cache on every retry.
    out("enabled","true")
    out("round",n)
    out("plan",plan["identity"])
    out("runtime",fingerprint(plan["runtime"]))
    out("matrix",json.dumps({"include":[{"model":m} for m in sorted(plan["tasks"])]},separators=(",",":")))

def prune_cache(path):
    files=sorted(path.rglob("*.json.gz"),key=lambda p:p.stat().st_mtime_ns,reverse=True)
    total=0
    for p in files:
        total+=p.stat().st_size
        if total>MAX_CACHE_BYTES:p.unlink(missing_ok=True)

def compute(n,mid,cache,output):
    s=guard()
    if s is None or s["round"]!=n:raise RuntimeError("operational research paused")
    session=Session(directory(n))
    if not re.fullmatch(r"[a-f0-9]{64}",mid):raise ValueError("invalid model")
    path=cache/"completed"/(session.plan["identity"]+".json.gz")
    try:envelope=check_worker(session.plan,mid,read_envelope(path))
    except (OSError,EOFError,ValueError,TypeError,KeyError):
        envelope=session.compute(mid,ROOT,cache/"scores")
        write_envelope(path,envelope)
    else:print("EXACT PLAN CHECKPOINT HIT",mid,flush=True)
    write_envelope(output,envelope)
    prune_cache(cache)

def finish(n,folder):
    s=guard()
    if s is None or s["round"]!=n:raise RuntimeError("operational research paused")
    session=Session(directory(n))
    current=read_json(STORE/"promotion"/"production.json")["events"][-1]
    if current!=session.plan["incumbentEvent"]:raise ValueError("adopted theory changed")
    for path in sorted(folder.rglob("*.json.gz")):
        env=read_envelope(path)
        session.accept(env["result"]["modelId"],env)
    if session.pending():
        print("RENEWAL INCOMPLETE",len(session.pending()),flush=True)
        raise RuntimeError("missing verified model checkpoints")
    control=incumbent_control(session.plan,current,ROOT)
    result=session.finish(control)
    # Staged boundary only. Never promote or advance state here; the public
    # report/adoption transaction is a separate verified integration step.
    print("VERIFIED STAGED BOUNDARY",n,result["adoption"],flush=True)

def main():
    p=argparse.ArgumentParser()
    sub=p.add_subparsers(dest="command",required=True)
    sub.add_parser("prepare")
    w=sub.add_parser("worker");w.add_argument("round",type=int);w.add_argument("model");w.add_argument("cache",type=Path);w.add_argument("output",type=Path)
    f=sub.add_parser("finish");f.add_argument("round",type=int);f.add_argument("folder",type=Path)
    a=p.parse_args()
    if a.command=="prepare":prepare()
    elif a.command=="worker":compute(a.round,a.model,a.cache,a.output)
    else:finish(a.round,a.folder)
if __name__=="__main__":main()
