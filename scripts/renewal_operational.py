"""Operational renewal coordinator.

Requires an explicit readiness flag AND an unpaused round. Until public and
promotion integration has been verified, the workflow is deliberately locked.
Canonical updates occur only after the verified handoff and live stop check.
"""
import argparse,json,os,re,subprocess,time
from pathlib import Path
from core.renewal_session import Session,prepare_inputs,incumbent_control,check_worker
from core.renewal_round import make_plan,read_envelope,write_envelope
from core.renewal_layout import fingerprint
from core.research_runtime import identity
from core.json_io import read_json
from core.renewal_handoff import stage
from core.renewal_persistence import persist
from research_maintenance import paused

ROOT=Path(__file__).resolve().parents[1]
STORE=ROOT/"data/history_cache/continuous_lab"
MAX_CACHE_BYTES=192*1024*1024

def allowed(state,config):
    n=state["round"]
    limit=config.get("pauseAfterRound")
    return type(n) is int and n>=201 and config.get("renewalOperationalReady") is True and config.get("renewalRuleV2Pending") is not True and (limit is None or (type(limit) is int and n<=limit))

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
        if data["years"][:5]!=list(range(2020,2025)):raise ValueError("five-year source not ready")
        from datetime import datetime,timezone
        started=datetime.now(timezone.utc).isoformat()
        cfg=read_json(ROOT/"scripts/research_maintenance.json")
        v2=cfg.get("renewalRuleV2Ready") is True
        if previous and "ruleState" in previous and not v2:
            raise ValueError("v2 research cannot silently revert to v1")
        if v2:
            from core.renewal_operational_v2 import make_plan as make_v2_plan
            if "rule_state" not in args:
                # Explicit cutover seed; never infer or reuse stale trial parents.
                from core.renewal_rule_cutover import verify_seed
                seed=verify_seed(STORE,n,previous)
                args={"parents":args["parents"],"retired":args["retired"],"rule_state":seed["ruleState"]}
            start=cfg.get("renewalSingleHeatStartRound")
            if start is not None and n>=start:
                from core.renewal_operational_v2 import single_inputs
                args=single_inputs(args,n,start)
            elif len(args["parents"]["score"])!=3:raise ValueError("single lineage cannot silently revert")
            plan=make_v2_plan(n,source_commit=data["sourceCommit"],raw_commit=commit,years=data["years"],
                              runtime=identity(ROOT),incumbent_event=current,root=ROOT,cache=ROOT/".ci-renewal-cache"/"generation",
                              seen_models=seen_models,seen_theories=seen_theories,code_commit=commit,started_at=started,
                              allocation_previous=previous if cfg.get('renewalAllocationStartRound') is not None and n>=cfg['renewalAllocationStartRound'] else None,**args)
        else:
            plan=make_plan(n,source_commit=data["sourceCommit"],raw_commit=commit,years=data["years"],
                           runtime=identity(ROOT),seen_models=seen_models,seen_theories=seen_theories,
                           pair_cache=previous.get("pairCache") if previous else None,**args)
            plan["startedAt"]=started
            plan["codeCommit"]=commit
            plan["incumbentEvent"]=current
            plan["identity"]=fingerprint({k:v for k,v in plan.items() if k!="identity"})
        session=Session(d,plan)
    plan=session.plan
    start=read_json(ROOT/"scripts/research_maintenance.json").get("renewalSingleHeatStartRound")
    if (start is not None and n>=start)!=(len(plan["parents"]["score"])==1):
        raise ValueError("frozen plan lineage does not match configured mode")
    if plan["round"]!=n or plan["runtime"]!=identity(ROOT):
        raise ValueError("frozen operational plan requires exact source runtime")
    current=read_json(STORE/"promotion"/"production.json")["events"][-1]
    if current!=plan["incumbentEvent"]:raise ValueError("incumbent changed inside immutable plan")
    # Model outputs are restored by exact plan-key cache on every retry.
    out("enabled","true")
    out("round",n)
    out("plan",plan["identity"])
    out("runtime",fingerprint(plan["runtime"]))
    # Durable worker checkpoints already present are not launched again.
    missing=session.pending()
    out("matrix",json.dumps({"include":[{"model":m} for m in missing]},separators=(",",":")))
    out("has_workers","true" if missing else "false")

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

def check_control(plan,current,envelope):
    if envelope["planIdentity"]!=plan["identity"] or envelope["runtime"]!=plan["runtime"]:
        raise ValueError("control plan or runtime mismatch")
    control=envelope["control"]
    if (control["sourceCommit"]!=plan["sourceCommit"] or control["rawCommit"]!=plan["rawCommit"]
        or control["record"]["id"]!=current["id"]
        or control["provenance"]["eventDigest"]!=fingerprint(current)
        or control["provenance"]["kind"]!="frozen-adopted-replay"
        or set(control["coverage"])!={str(y) for y in plan["years"]}
        or set(control["record"]["yearly"])!=set(control["coverage"])
        or set(control["provenance"]["fingerprints"])!=set(control["coverage"])):
        raise ValueError("control provenance mismatch")
    for y,ids in control["coverage"].items():
        fp=control["provenance"]["fingerprints"][y]
        if (not ids or len(ids)!=len(set(ids)) or control["record"]["yearly"][y]["n"]!=len(ids)
            or fp["races"]!=len(ids) or not re.fullmatch(r"[0-9a-f]{64}",fp["sha256"])):
            raise ValueError("control coverage mismatch")
    return control

def compute_control(n,output):
    s=guard()
    if s is None or s["round"]!=n:raise RuntimeError("operational research paused")
    plan=Session(directory(n)).plan
    if plan["runtime"]!=identity(ROOT):raise ValueError("control runtime mismatch")
    current=read_json(STORE/"promotion"/"production.json")["events"][-1]
    if current!=plan["incumbentEvent"]:raise ValueError("adopted theory changed")
    started=time.perf_counter()
    control=incumbent_control(plan,current,ROOT)
    envelope={"planIdentity":plan["identity"],"runtime":plan["runtime"],"control":control}
    check_control(plan,current,envelope)
    write_envelope(output,envelope)
    print("TIMING incumbent_control",round(time.perf_counter()-started,3),flush=True)

def finish(n,folder,control_path=None):
    s=guard()
    if s is None or s["round"]!=n:raise RuntimeError("operational research paused")
    session=Session(directory(n))
    current=read_json(STORE/"promotion"/"production.json")["events"][-1]
    if current!=session.plan["incumbentEvent"]:raise ValueError("adopted theory changed")
    start=time.perf_counter()
    for path in sorted(folder.rglob("*.json.gz")):
        session.accept_file(path)
    print("TIMING worker_artifact_validation",round(time.perf_counter()-start,3),flush=True)
    start=time.perf_counter()
    control=None
    if control_path is not None:
        try:
            control=check_control(session.plan,current,read_envelope(control_path))
        except (OSError,EOFError,ValueError,TypeError,KeyError,AttributeError) as exc:
            print("PARALLEL CONTROL UNAVAILABLE; exact replay fallback",str(exc),flush=True)
    if control is None:
        control=incumbent_control(session.plan,current,ROOT)
    else:
        print("VERIFIED PARALLEL INCUMBENT CONTROL",flush=True)
    print("TIMING incumbent_load_or_replay",round(time.perf_counter()-start,3),flush=True)
    start=time.perf_counter()
    result=session.finish(control)
    print("TIMING review_and_parent_merge",round(time.perf_counter()-start,3),flush=True)
    start=time.perf_counter()
    complete(session,result,control,s,current)
    print("TIMING independent_replay_and_handoff",round(time.perf_counter()-start,3),flush=True)
    print("VERIFIED ROUND HANDOFF",n,result["adoption"],flush=True)

def complete(session,result,control,state,current):
    import continuous_lab as lab
    import logic_lab as old
    import promotion_gate as gate
    import production_replay as projection
    from core.renewal_inference import verify_replay
    from core.frozen_raw_days import reader
    from core.renewal_report import prepare_records
    from tempfile import TemporaryDirectory
    from unittest.mock import patch
    from copy import deepcopy
    plan=session.plan
    winner=result["selected"];mid=winner["modelId"]
    expected=read_envelope(session.path(mid))["result"]["records"][winner["id"]]
    model=plan["tasks"][mid]["model"];rule=winner["bestRule"]
    days=[d for y in plan["years"] for d in lab.read_year(plan["sourceCommit"],y)]
    print("INDEPENDENT REPLAY",n if (n:=plan["round"]) else plan["round"],mid,winner["id"],
          model.get("spec",{}).get("config",{}).get("algorithm","histogram/default"),flush=True)
    replay_start=time.perf_counter()
    proof=verify_replay(model,rule,days,expected,reader(ROOT,plan["rawCommit"]),parallel=True)
    print("TIMING independent_replay",round(time.perf_counter()-replay_start,3),flush=True)
    if plan.get("version")=="renewal-round-v2":
        from core.renewal_operational_v2 import with_replay
        result=with_replay(plan,result,proof)
    proof.update(planIdentity=plan["identity"],boundaryDigest=fingerprint(result),modelId=mid,productionPromoted=False)
    baseline={}
    for d in days:
        t=baseline.setdefault(d["date"][:4],old.bucket())
        for r in d["races"]:
            if not lab.excluded(r):old.add(t,projection.baseline(r),r["result"])
    incumbent={**control["record"],"spec":current.get("spec"),"predictionFingerprints":control["provenance"]["fingerprints"]}
    cfg=gate.config()
    if gate.comparison_incumbent(cfg)!=current:raise ValueError("incumbent changed before handoff")
    pp,report=prepare_records(plan,result,incumbent,baseline,proof)
    hist=gate.historical_gate(report["champion"],report,current)
    status=gate.adoption_status(report["champion"],hist,current,cfg,gate.today())
    event=None
    if status=="qualified":
        # Build the proposed event and exact projection outside the canonical
        # store. No adoption is visible until the complete Git transaction.
        runtime=gate.runtime_manifest()
        if runtime["runtime"]!=plan["runtime"]:raise ValueError("adoption runtime changed")
        with TemporaryDirectory(prefix="predictjra-renewal-preflight-") as tmp:
            from core.json_io import write_json
            temp=Path(tmp);rp=temp/"rounds"/str(plan["round"])
            write_json(rp/"report.json",report)
            def preflight(proposed):
                cache=temp/"replay"
                with patch.multiple(projection,CACHE=cache,MANIFEST=cache/"manifest.json",research_store=lambda:temp):
                    ready=projection.prepare([*cfg["events"],proposed],activate=False)
                    if not ready or not ready.get("researchVerification"):raise ValueError("adoption preflight incomplete")
            with patch.object(gate,"CONFIG",temp/"production.json"):
                event=gate.new_event(deepcopy(cfg),{**report["champion"],"codeDigest":gate.digest(),"runtimeManifest":runtime},
                    current,lab.live_data(),"promote",{"mode":"historical-only","round":plan["round"],
                    "sourceCommit":plan["sourceCommit"],"historical":hist},preflight=preflight)
    bundle=stage(plan,result,incumbent,baseline,proof,state,cfg,verified_event=event)
    if guard()!=state:raise ValueError("state or maintenance changed before persistence")
    persist(STORE,bundle,read_json(ROOT/"scripts/research_maintenance.json"))
    out("complete","true")

def main():
    p=argparse.ArgumentParser()
    sub=p.add_subparsers(dest="command",required=True)
    sub.add_parser("prepare")
    sub.add_parser("active")
    w=sub.add_parser("worker");w.add_argument("round",type=int);w.add_argument("model");w.add_argument("cache",type=Path);w.add_argument("output",type=Path)
    f=sub.add_parser("finish");f.add_argument("round",type=int);f.add_argument("folder",type=Path);f.add_argument("--control",type=Path)
    c=sub.add_parser("control");c.add_argument("round",type=int);c.add_argument("output",type=Path)
    a=p.parse_args()
    if a.command=="prepare":prepare()
    elif a.command=="active":print("true" if guard() is not None else "false")
    elif a.command=="worker":compute(a.round,a.model,a.cache,a.output)
    elif a.command=="control":compute_control(a.round,a.output)
    else:finish(a.round,a.folder,a.control)
if __name__=="__main__":main()
