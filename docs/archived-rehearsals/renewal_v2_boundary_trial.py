"""Full boundary rehearsal, using verified immutable previous trial layouts.
No production writes or dispatch. Output is only an isolated CI artifact.
"""
import argparse,json
from pathlib import Path
from core.renewal_envelope import read_envelope,write_envelope
from core.renewal_layout import fingerprint
from core.renewal_rule_boundary_v2 import make_tasks,finalize
from core.renewal_worker import evaluate_model
from core.renewal_session import incumbent_control
from core.research_runtime import identity
from core.renewal_inference import verify_replay
from core.frozen_raw_days import reader
import continuous_lab as lab

ROOT=Path(__file__).resolve().parents[1]
STORE=ROOT/"data/history_cache/continuous_lab"
ROUNDS={"A":243,"B":244,"C":245}

def path(base,heat,kind,slot=None):
    return base/(heat+"-"+kind+("-"+str(slot) if slot is not None else "")+".json.gz")

def prepare(heat,inputs,out):
    prior=read_envelope(path(inputs,heat,"plan"))
    report=json.loads((STORE/"rounds"/str(ROUNDS[heat])/"report.json").read_text())
    if prior["layout"]["heat"]!=heat or prior["layout"]["round"]!=ROUNDS[heat]+3 or prior["source"]!=report["sourceCommit"] or prior["raw"]!=report["rawCommit"] or prior["productionPromoted"] is not False:
        raise ValueError("unexpected prior trial plan")
    boundary=read_envelope(STORE/"renewal_sessions"/"245"/"boundary.json.gz")
    event=json.loads((STORE/"promotion"/"production.json").read_text())["events"][-1]
    tasks,refs=make_tasks(prior["layout"],boundary["parents"])
    plan={**prior,"trialSourceDigest":fingerprint(prior),"years":report["developmentYears"]+report["checkYears"],
          "parents":boundary["parents"],"retired":boundary["retired"],"tasks":tasks,"parentRefs":refs,
          "incumbentEvent":event,"runtime":identity(ROOT),"taskOrder":list(tasks)}
    write_envelope(path(out,heat,"full-plan"),plan)
    print("PASS full boundary plan",heat,len(tasks),len(plan["years"]),flush=True)

def compute(heat,slot,inputs,out,cache):
    p=read_envelope(path(inputs,heat,"full-plan"))
    if identity(ROOT)!=p["runtime"]:raise ValueError("runtime changed")
    mid=p["taskOrder"][slot];task=p["tasks"][mid]
    worker=evaluate_model(task["model"],task["theories"],source_commit=p["source"],raw_commit=p["raw"],
                          years=p["years"],root=ROOT,cache=cache)
    write_envelope(path(out,heat,"full-worker",slot),{"planDigest":fingerprint(p),"result":worker})

def control(heat,inputs,out):
    p=read_envelope(path(inputs,heat,"full-plan"))
    if identity(ROOT)!=p["runtime"]:raise ValueError("runtime changed")
    control=incumbent_control({"sourceCommit":p["source"],"rawCommit":p["raw"],"years":p["years"]},p["incumbentEvent"],ROOT)
    write_envelope(path(out,heat,"control"),{"planDigest":fingerprint(p),"control":control})

def finish(heat,inputs,out):
    p=read_envelope(path(inputs,heat,"full-plan"));key=fingerprint(p)
    if identity(ROOT)!=p["runtime"]:raise ValueError("runtime changed")
    workers={}
    for i,mid in enumerate(p["taskOrder"]):
        env=read_envelope(path(inputs,heat,"full-worker",i))
        if env["planDigest"]!=key or env["result"]["modelId"]!=mid:raise ValueError("stale worker")
        workers[mid]=env["result"]
    env=read_envelope(path(inputs,heat,"control"))
    if env["planDigest"]!=key:raise ValueError("stale incumbent")
    result=finalize(p,workers,env["control"])
    winner=result["selected"];mid=winner["modelId"];model=p["tasks"][mid]["model"]
    record=workers[mid]["records"][winner["id"]]
    days=[d for y in p["years"] for d in lab.read_year(p["source"],y)]
    proof=verify_replay(model,winner["bestRule"],days,record,reader(ROOT,p["raw"]))
    result["independentReplay"]=proof
    write_envelope(path(out,heat,"full-summary"),result)
    print("PASS full boundary",heat,result["candidateCount"],result["workerCount"],winner["researchScore"],winner["validationScore"],result["adoption"],proof["exactPicksVerified"],flush=True)

def main():
    a=argparse.ArgumentParser()
    a.add_argument("stage",choices=("prepare","compute","control","finish"));a.add_argument("heat",choices=tuple(ROUNDS))
    a.add_argument("--slot",type=int,choices=range(15));a.add_argument("--inputs",type=Path,default=Path("trial-input"))
    a.add_argument("--out",type=Path,default=Path("trial-output"));a.add_argument("--cache",type=Path,default=Path("trial-cache"))
    p=a.parse_args()
    if p.stage=="prepare":prepare(p.heat,p.inputs,p.out)
    elif p.stage=="compute":
        if p.slot is None:a.error("--slot required")
        compute(p.heat,p.slot,p.inputs,p.out,p.cache)
    elif p.stage=="control":control(p.heat,p.inputs,p.out)
    else:finish(p.heat,p.inputs,p.out)
if __name__=="__main__":main()
