"""Branch-only real-data trial, with separate immutable artifacts per stage."""
import argparse
import json
from pathlib import Path
from core.renewal_envelope import read_envelope,write_envelope
from core.renewal_generation import model_id
from core.renewal_layout import RESEARCH_YEARS,ROLES,fingerprint
from core.renewal_rule_policy import canonical_rule,rule_id
from core.renewal_rule_round_v2 import (theories,model_slots,build_layout,select_from_workers,actual_bank,summarize)
from core.renewal_worker import evaluate_model

ROOT=Path(__file__).resolve().parents[1]
STORE=ROOT/"data/history_cache/continuous_lab"
# Fixed three-heat rehearsal evidence, not a decision on live cutover.
ROUNDS={"A":243,"B":244,"C":245}

def fixture(heat):
    n=ROUNDS[heat]
    report=json.loads((STORE/"rounds"/str(n)/"report.json").read_text())
    models={};rules={}
    for row in report["ranked"]:
        model=row["spec"]["model"];rule=canonical_rule(row["spec"]["rule"])
        models.setdefault(model_id(model),model);rules.setdefault(rule_id(rule),rule)
    if len(models)!=9 or len(report["ranked"])!=108:raise ValueError("invalid seed report")
    return {"heat":heat,"seedRound":n,"round":n+3,"models":[models[k] for k in sorted(models)],
            "bank":[{"id":k,"rule":rules[k]} for k in sorted(rules)],
            "source":report["sourceCommit"],"raw":report["rawCommit"],"years":list(RESEARCH_YEARS)}

def path(base,heat,kind,slot=None):
    return base/(heat+"-"+kind+("-"+str(slot) if slot is not None else "")+".json.gz")

def seed(heat,slot,out,cache):
    f=fixture(heat);model=f["models"][slot];rules=[r["rule"] for r in f["bank"]]
    result=evaluate_model(model,theories(model,rules),source_commit=f["source"],raw_commit=f["raw"],
                          years=f["years"],root=ROOT,cache=cache)
    write_envelope(path(out,heat,"seed",slot),{"fixture":fingerprint(f),"result":result})

def gather(base,heat,kind,identity):
    workers={}
    for i in range(9):
        e=read_envelope(path(base,heat,kind,i))
        if e["fixture"]!=identity:raise ValueError("stale trial artifact")
        row=e["result"]
        if row["modelId"] in workers:raise ValueError("duplicate worker artifact")
        workers[row["modelId"]]=row
    return workers

def plan(heat,inputs,out,cache):
    f=fixture(heat)
    workers=gather(inputs,heat,"seed",fingerprint(f))
    selected=select_from_workers(f["bank"],f["models"],workers,years=f["years"],source=f["source"],raw=f["raw"],initial=True)
    del workers
    boundary=read_envelope(STORE/"renewal_sessions"/"245"/"boundary.json.gz")
    initial=json.loads((STORE/"renewal_initial_parents.json").read_text())
    seen_models=set(initial["evidenceDigests"]);seen_theories=set()
    for n in range(201,246):
        old=read_envelope(STORE/"renewal_sessions"/str(n)/"plan.json.gz")
        seen_models.update(old["tasks"])
        seen_theories.update(t["id"] for task in old["tasks"].values() for t in task["theories"])
    models=model_slots(f["round"],boundary["parents"],updated=boundary["commonReview"]["updated"],
                       seen_models=seen_models,seen_theories=seen_theories,retired=boundary["retired"])
    bank,evidence=actual_bank(f["round"],models,selected["parents"],[r["rule"] for r in f["bank"]],
                              source=f["source"],raw=f["raw"],root=ROOT,cache=cache)
    layout=build_layout(f["round"],models,bank)
    payload={"fixture":fingerprint(f),"layout":layout,"seedParents":selected,"generationEvidence":evidence,
             "source":f["source"],"raw":f["raw"],"years":f["years"],"productionPromoted":False}
    write_envelope(path(out,heat,"plan"),payload)
    print("PASS shared layout",heat,len(bank),layout["theoryCount"],flush=True)

def compute(heat,slot,inputs,out,cache):
    p=read_envelope(path(inputs,heat,"plan"))
    m=p["layout"]["models"][slot]
    worker=evaluate_model(m["model"],m["theories"],source_commit=p["source"],raw_commit=p["raw"],
                          years=p["years"],root=ROOT,cache=cache)
    write_envelope(path(out,heat,"worker",slot),{"fixture":fingerprint(p),"result":worker})

def finish(heat,inputs,out):
    p=read_envelope(path(inputs,heat,"plan"))
    workers=gather(inputs,heat,"worker",fingerprint(p))
    result=summarize(p["layout"],workers,source=p["source"],raw=p["raw"],years=p["years"],incumbent=p["seedParents"]["parentIds"])
    result["planDigest"]=fingerprint(p)
    write_envelope(path(out,heat,"summary"),result)
    print("PASS actual research",heat,result["candidateCount"],result["ranked"][0],flush=True)

def main():
    p=argparse.ArgumentParser()
    p.add_argument("stage",choices=("seed","plan","compute","finish"))
    p.add_argument("heat",choices=tuple(ROUNDS));p.add_argument("--slot",type=int,choices=range(9))
    p.add_argument("--inputs",type=Path,default=Path("trial-input"))
    p.add_argument("--out",type=Path,default=Path("trial-output"))
    p.add_argument("--cache",type=Path,default=Path("trial-cache"))
    a=p.parse_args()
    # No invocation in the operational workflow and no writes in data/.
    if a.stage in ("seed","compute") and a.slot is None:p.error("--slot is required")
    if a.stage=="seed":seed(a.heat,a.slot,a.out,a.cache)
    elif a.stage=="plan":plan(a.heat,a.inputs,a.out,a.cache)
    elif a.stage=="compute":compute(a.heat,a.slot,a.inputs,a.out,a.cache)
    else:finish(a.heat,a.inputs,a.out)
if __name__=="__main__":main()
