"""Targeted R265/R266 replay diagnosis, never a writer or a gate bypass."""
import argparse,json,os,platform
from pathlib import Path
from core.json_io import read_json
from core.renewal_generation import model_id,theory_id
from core.renewal_worker import evaluate_model
from core.research_runtime import identity

ROOT=Path(__file__).resolve().parents[1]
STORE=ROOT/"data/history_cache/continuous_lab"
MODELS={265:"d82159d5754e12c2197289cc6d99366d5c0d77c8260691633fac4e0002ecd913",
        266:"892823904f785828595126b1124d7f73063ddc15b623b4c3dd958b7304776a7e"}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--round",type=int,choices=MODELS,required=True)
    p.add_argument("--mode",choices=("native","converted"),required=True)
    p.add_argument("--years",choices=("research","all"),required=True)
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    report=read_json(STORE/"rounds"/str(a.round)/"report.json")
    rows=[r for r in report["ranked"] if r["modelId"]==MODELS[a.round]]
    assert len(rows)==12
    model=rows[0]["spec"]["model"]
    assert model_id(model)==MODELS[a.round]
    years=report["developmentYears"]+(report["checkYears"] if a.years=="all" else [])
    policies=[]
    for r in rows:
        native=r["spec"]["rule"]
        if a.mode=="converted":
            from core.renewal_rule_policy import canonical_rule
            policies.append(canonical_rule(native))
        else:policies.append(native)
    tasks=[{"id":theory_id(model,r),"policy":r} for r in policies]
    assert len({r["id"] for r in tasks})==12
    print("DIAGNOSIS",a.round,a.mode,a.years,model["spec"]["config"],flush=True)
    print("ORIGINAL RUNTIME",json.dumps(report["researchManifest"]["runtime"],sort_keys=True),flush=True)
    print("ACTUAL RUNTIME",json.dumps(identity(ROOT),sort_keys=True),flush=True)
    print("CPU",next((x for x in Path("/proc/cpuinfo").read_text().splitlines() if x.startswith("model name")),"unknown"),flush=True)
    result=evaluate_model(model,tasks,source_commit=report["sourceCommit"],raw_commit=report["rawCommit"],years=years,root=ROOT,cache=ROOT/".ci-cutover-diagnosis")
    output={"round":a.round,"mode":a.mode,"years":a.years,"runtime":result["runtime"],"coverage":result["coverage"],"rows":{}}
    mismatches=0
    for row,t in zip(rows,tasks,strict=True):
        got=result["records"][t["id"]]
        diff={str(y):{k:[v,got["yearly"][str(y)][k]] for k,v in row["yearly"][str(y)].items() if v!=got["yearly"][str(y)][k]} for y in years}
        diff={y:d for y,d in diff.items() if d}
        if diff:
            mismatches+=1
            print("MISMATCH",row["id"],json.dumps(row["spec"]["rule"],sort_keys=True),json.dumps(diff,sort_keys=True),flush=True)
        output["rows"][row["id"]]={"yearly":got["yearly"],"predictions":got["predictions"],"diff":diff}
    output["mismatches"]=mismatches
    a.out.parent.mkdir(parents=True,exist_ok=True);a.out.write_text(json.dumps(output,separators=(",",":")))
    print("DIAGNOSIS COMPLETE",a.round,a.mode,a.years,"mismatched candidates",mismatches,flush=True)
if __name__=="__main__":main()
