"""Read-only CI rehearsal of three consecutive, newly computed v2 rounds.

The checkout is never used as the research persistence destination. Every
canonical transaction is verified in a temporary store; only test artifacts
are uploaded. No dispatch, main update or production activation.
"""
import argparse, json, time, subprocess
from pathlib import Path
from datetime import datetime,timezone
from tempfile import TemporaryDirectory
from unittest.mock import patch
from copy import deepcopy
from core.renewal_envelope import read_envelope,write_envelope
from core.renewal_rule_state_v2 import initialize,rule_snapshot
from core.renewal_operational_v2 import make_plan
from core.renewal_session import Session,incumbent_control,prepare_inputs,check_worker
from core.research_runtime import identity
from core.json_io import read_json,write_json
from core.renewal_layout import fingerprint
from renewal_v2_trial import fixture,ROOT,STORE
import renewal_operational as op
import promotion_gate as gate

HEATS="ABC"
FIRST=246

def path(base,heat,kind):
    return base/f"{heat}-{kind}.json.gz"

def frozen(heat,base):
    p=read_envelope(path(base,heat,"plan"))
    assert p["round"]==FIRST+HEATS.index(heat) and p["runtime"]==identity(ROOT)
    return p

def history(base,heat):
    initial=read_json(STORE/"renewal_initial_parents.json")
    seen_models=set(initial["evidenceDigests"]);seen_theories=set()
    plans=[read_envelope(STORE/"renewal_sessions"/str(n)/"plan.json.gz") for n in range(201,FIRST)]
    plans.extend(frozen(h,base) for h in HEATS[:HEATS.index(heat)])
    for p in plans:
        seen_models.update(p["tasks"])
        seen_theories.update(t["id"] for task in p["tasks"].values() for t in task["theories"])
    return seen_models,seen_theories

def prepare(heat,base,out,cache):
    start=time.time();t=time.perf_counter();n=FIRST+HEATS.index(heat)
    if heat=="A":
        seed={h:read_envelope(path(base,h,"full-plan")) for h in HEATS}
        rs=initialize(FIRST,{h:rule_snapshot(seed[h]["layout"]["round"]-3,seed[h]["seedParents"],fixture(h)["bank"]) for h in HEATS})
        prior=read_envelope(STORE/"renewal_sessions"/str(FIRST-1)/"boundary.json.gz")
        args={"parents":prior["parents"],"retired":prior["retired"],"rule_state":rs}
        cfg=read_json(STORE/"promotion"/"production.json")
    else:
        prev=read_envelope(path(base,HEATS[HEATS.index(heat)-1],"handoff"))
        args=prepare_inputs(n,None,prev["boundary"])
        cfg=prev["production"]
    report=read_json(STORE/"rounds"/str(FIRST-1)/"report.json")
    seen_models,seen_theories=history(base,heat)
    commit=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip()
    p=make_plan(n,source_commit=report["sourceCommit"],raw_commit=report["rawCommit"],
                years=report["developmentYears"]+report["checkYears"],runtime=identity(ROOT),
                incumbent_event=gate.comparison_incumbent(cfg),root=ROOT,cache=cache,
                seen_models=seen_models,seen_theories=seen_theories,code_commit=commit,
                started_at=datetime.fromtimestamp(start,timezone.utc).isoformat(),**args)
    with TemporaryDirectory() as tmp:
        s=Session(Path(tmp),p)
        assert len(s.pending())==15 and Session(s.directory).plan==p
    write_envelope(path(out,heat,"plan"),p)
    write_envelope(path(out,heat,"context"),{"planIdentity":p["identity"],"production":cfg,
        "prepareSeconds":time.perf_counter()-t,"startedEpoch":start})
    print("TIMING prepare",heat,time.perf_counter()-t,p["generationEvidence"],flush=True)

def worker(heat,slot,base,out,cache):
    t=time.perf_counter();p=frozen(heat,base);mid=p["taskOrder"][slot]
    with TemporaryDirectory() as tmp:
        session=Session(Path(tmp),p)
        env=session.compute(mid,ROOT,cache)
    env["trialSeconds"]=time.perf_counter()-t
    write_envelope(path(out,heat,f"worker-{slot}"),env)
    print("TIMING worker",heat,slot,env["trialSeconds"],flush=True)

def control(heat,base,out):
    t=time.perf_counter();p=frozen(heat,base)
    c=incumbent_control(p,p["incumbentEvent"],ROOT)
    env={"planIdentity":p["identity"],"runtime":p["runtime"],"control":c}
    op.check_control(p,p["incumbentEvent"],env)
    env["trialSeconds"]=time.perf_counter()-t
    write_envelope(path(out,heat,"control"),env)
    print("TIMING incumbent",heat,env["trialSeconds"],flush=True)

def reject(fn):
    try:fn()
    except (ValueError,OSError,KeyError):return
    raise AssertionError("invalid transaction accepted")

def finish(heat,base,out):
    t=time.perf_counter();p=frozen(heat,base);n=p["round"]
    ctx=read_envelope(path(base,heat,"context"))
    assert ctx["planIdentity"]==p["identity"]
    cfg=ctx["production"];current=gate.comparison_incumbent(cfg)
    assert current==p["incumbentEvent"]
    c=read_envelope(path(base,heat,"control"))
    control=op.check_control(p,current,c)
    worker_times=[]
    with TemporaryDirectory() as tmp:
        store=Path(tmp);session=Session(store/"renewal_sessions"/str(n),p)
        state={"version":"continuous-v1","round":n,"years":p["years"],"reports":[]}
        write_json(store/"state.json",state)
        write_json(store/"promotion"/"production.json",cfg)
        for i,mid in enumerate(p["taskOrder"]):
            env=read_envelope(path(base,heat,f"worker-{i}"))
            worker_times.append(env.pop("trialSeconds"))
            if i==14:
                assert Session(session.directory).pending()==[mid]
                reject(lambda:session.finish(control))
                reject(lambda:check_worker(p,mid,{**env,"planIdentity":"stale"}))
            session.accept(mid,env)
        session=Session(session.directory)
        assert not session.pending()
        merge_start=time.perf_counter()
        result=session.finish(control)
        merge_seconds=time.perf_counter()-merge_start
        assert result["candidateCount"]==108 and result["workerCount"]==15
        complete_start=time.perf_counter()
        # Execute the same independent replay, adoption gate and persistence
        # as production. All mutable paths, state and config are sandboxed.
        outputs={}
        with patch.multiple(op,STORE=store,guard=lambda:read_json(store/"state.json"),out=lambda k,v:outputs.update({k:v})),patch.object(gate,"config",lambda:deepcopy(cfg)):
            op.complete(session,result,control,state,current)
        complete_seconds=time.perf_counter()-complete_start
        assert outputs=={"complete":"true"}
        bundle=read_envelope(session.directory/"handoff.json.gz")
        boundary=bundle["boundary"]
        assert read_json(store/"state.json")["round"]==n+1
        assert read_json(store/"latest.json")==bundle["report"]
        assert read_json(store/"promotion"/"production.json")==bundle["production"]
        assert prepare_inputs(n+1,None,boundary)["rule_state"]==boundary["ruleState"]
        assert boundary["independentReplay"]["exactPicksVerified"]==sum(boundary["raceCounts"].values())
        assert all(boundary["ruleState"]["heats"][h]==p["ruleStateBefore"]["heats"][h] for h in HEATS if h!=heat)
        assert all(boundary["parents"][r][i]==p["parents"][r][i] for r in ("score","stability","expansion") for i,h in enumerate(HEATS) if h!=heat)
        write_envelope(path(out,heat,"handoff"),bundle)
    finish_seconds=time.perf_counter()-t
    phases={"heat":heat,"round":n,"prepareSeconds":ctx["prepareSeconds"],
        "workerSeconds":worker_times,"incumbentSeconds":c["trialSeconds"],
        "mergeSeconds":merge_seconds,"replayAndPersistSeconds":complete_seconds,
        "finishSeconds":finish_seconds,
        "computeCriticalPathSeconds":ctx["prepareSeconds"]+max(*worker_times,c["trialSeconds"])+finish_seconds,
        "elapsedWithSchedulingSeconds":time.time()-ctx["startedEpoch"],
        "researchScore":boundary["selected"]["researchScore"],"validationScore":boundary["selected"]["validationScore"],
        "raceCount":sum(boundary["raceCounts"].values()),"adoptionStatus":bundle["decision"]["status"],
        "planIdentity":p["identity"]}
    write_json(out/f"{heat}-timing.json",phases)
    print("PASS end-to-end",json.dumps(phases),flush=True)

def main():
    a=argparse.ArgumentParser()
    a.add_argument("stage",choices=("prepare","worker","control","finish"))
    a.add_argument("heat",choices=tuple(HEATS));a.add_argument("--slot",type=int,choices=range(15))
    a.add_argument("--inputs",type=Path,default=Path("trial-input"))
    a.add_argument("--out",type=Path,default=Path("trial-output"))
    a.add_argument("--cache",type=Path,default=Path("trial-cache"))
    p=a.parse_args()
    if p.stage=="prepare":prepare(p.heat,p.inputs,p.out,p.cache)
    elif p.stage=="worker":worker(p.heat,p.slot,p.inputs,p.out,p.cache)
    elif p.stage=="control":control(p.heat,p.inputs,p.out)
    else:finish(p.heat,p.inputs,p.out)
if __name__=="__main__":main()
