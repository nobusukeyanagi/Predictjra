"""Full nine-model rehearsal, separate from canonical R201.

Only writes to supplied temporary paths. A frozen, verified incumbent seed
is reused solely when the exact original data snapshot matches.
"""
import argparse,json
from pathlib import Path
from core.renewal_round import make_plan,worker,merge,write_envelope,read_envelope,validate_plan
from core.research_runtime import identity
from core.renewal_layout import fingerprint
from prepare_renewal_evidence import ROOT,STORE,inputs,hold

def main():
    p=argparse.ArgumentParser()
    sub=p.add_subparsers(dest="cmd",required=True)
    a=sub.add_parser("prepare");a.add_argument("plan",type=Path)
    a=sub.add_parser("worker");a.add_argument("plan",type=Path);a.add_argument("model");a.add_argument("output",type=Path);a.add_argument("cache",type=Path)
    a=sub.add_parser("merge");a.add_argument("plan",type=Path);a.add_argument("workers",type=Path);a.add_argument("output",type=Path)
    args=p.parse_args()
    hold()
    seed,_,_=inputs()
    if args.cmd=="prepare":
        initial=json.loads((STORE/"renewal_initial_parents.json").read_text())
        assert initial["seedDigest"]==fingerprint(seed)
        plan=make_plan(204,initial["parents"],source_commit=seed["sourceCommit"],raw_commit=seed["rawCommit"],
                       years=seed["developmentYears"]+seed["checkYears"],runtime=identity(ROOT))
        # The fixture has the same provenance fields as the operational plan.
        import subprocess
        from datetime import datetime,timezone
        plan["codeCommit"]=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip()
        plan["startedAt"]=datetime.now(timezone.utc).isoformat()
        plan["incumbentEvent"]=json.loads((STORE/"promotion"/"production.json").read_text())["events"][-1]
        plan["identity"]=fingerprint({k:v for k,v in plan.items() if k!="identity"})
        write_envelope(args.plan,plan)
        print("matrix="+json.dumps({"include":[{"model":m} for m in sorted(plan["tasks"])]},separators=(",",":")))
    else:
        plan=read_envelope(args.plan);validate_plan(plan)
        assert plan["round"]==204 and plan["sourceCommit"]==seed["sourceCommit"] and plan["rawCommit"]==seed["rawCommit"]
        assert plan["years"]==seed["developmentYears"]+seed["checkYears"]
        if args.cmd=="worker":
            result=worker(plan,args.model,ROOT,args.cache)
            write_envelope(args.output,result)
        else:
            import continuous_lab as lab
            initial=json.loads((STORE/"renewal_initial_parents.json").read_text())
            current=json.loads((STORE/"promotion"/"production.json").read_text())["events"][-1]["id"]
            assert current==initial["incumbentId"] and initial["seedDigest"]==fingerprint(seed)
            row=seed["controls"][current]
            # Verify exact original coverage independently, not inferred from
            # aggregate counts. The seed's frozen adopted replay is provenance.
            coverage={str(y):[str(r["raceId"]) for d in lab.read_year(seed["sourceCommit"],y) for r in d["races"] if not lab.excluded(r)] for y in plan["years"]}
            assert set(row["predictionFingerprints"])==set(coverage)
            assert all(row["predictionFingerprints"][y]["races"]==len(ids)==row["yearly"][y]["n"] for y,ids in coverage.items())
            control={"sourceCommit":seed["sourceCommit"],"rawCommit":seed["rawCommit"],"coverage":coverage,
                     "record":{"id":current,"yearly":row["yearly"]},
                     "provenance":{"kind":"verified-frozen-five-year-seed","digest":fingerprint(row),"seedDigest":fingerprint(seed)}}
            result=merge(plan,[read_envelope(path) for path in sorted(args.workers.rglob("*.json.gz"))],control)
            assert len(result["ranked"])==108 and len(result["parents"])==3 and not result["adoption"]["productionPromoted"]
            write_envelope(args.output,result)
            print("PASS nine-model full rehearsal",result["workerCount"],"workers",result["selected"]["id"],result["adoption"]["checks"],flush=True)
    hold()
if __name__=="__main__":main()
