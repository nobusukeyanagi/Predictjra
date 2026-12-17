"""Exercise actual renewal adoption verification/dispatch without adoption."""
import argparse,json,tempfile
from pathlib import Path
from unittest.mock import patch
from core.renewal_envelope import read_envelope
from core.renewal_report import prepare_records
from core.adopted_runtime import replay
from core.frozen_inference import predict as frozen_predict
from core.prediction_fingerprint import PredictionFingerprint
from prepare_renewal_evidence import hold,inputs,ROOT,STORE
import continuous_lab as lab
import production_replay as projection
import promotion_gate as gate
import logic_lab as old

def main():
    p=argparse.ArgumentParser()
    for key in ("plan","boundary","proof"):p.add_argument(key,type=Path)
    a=p.parse_args();hold()
    plan,boundary,proof=[read_envelope(x) for x in (a.plan,a.boundary,a.proof)]
    seed,_,_=inputs()
    assert plan["round"]==204 and plan["sourceCommit"]==seed["sourceCommit"] and plan["rawCommit"]==seed["rawCommit"]
    incumbent=seed["controls"][boundary["adoption"]["incumbentId"]]
    days=[d for y in plan["years"] for d in lab.read_year(plan["sourceCommit"],y)]
    base={}
    for d in days:
        t=base.setdefault(d["date"][:4],old.bucket())
        for r in d["races"]:
            if not lab.excluded(r):old.add(t,projection.baseline(r),r["result"])
    pp,report=prepare_records(plan,boundary,incumbent,base,proof)
    chosen=report["champion"]
    # A proposed event exists only in memory for exercising the dispatcher.
    # It is not registered, and the actual historical gate must remain unchanged.
    event={"id":chosen["id"],"eventId":"0123456789abcdef","event":"promote","spec":chosen["spec"],
           "codeDigest":gate.digest(),"runtimeManifest":gate.runtime_manifest(),
           "reason":{"round":204,"sourceCommit":plan["sourceCommit"]}}
    assert gate.historical_gate(chosen,report,{"id":incumbent["id"]})["checks"]==boundary["adoption"]["checks"]
    with tempfile.TemporaryDirectory() as tmp:
        temp=Path(tmp);rp=temp/"rounds"/"204";rp.mkdir(parents=True)
        (rp/"report.json").write_text(json.dumps(report),encoding="utf-8")
        with patch.multiple(projection,CACHE=temp/"replay",MANIFEST=temp/"manifest.json",research_store=lambda:temp):
            proof2=projection.verify_adoption(event,[event])
            assert proof2["predictionFingerprints"]==proof["predictionFingerprints"]
            assert proof2["years"]==chosen["yearly"]
            assert not (temp/"manifest.json").exists()
            assert projection.verify_adoption(event,[event])==proof2
        target=days[-1];prior=days[:-1]
        # The frozen subprocess must reproduce the exact final-day picks,
        # including exclusions, from the committed runtime.
        picks=frozen_predict(ROOT,event,target["date"],prior,target["races"],raw_commit=plan["rawCommit"])
        expected={r["raceId"] for r in target["races"] if not lab.excluded(r)}
        assert set(picks)==expected
        from core.renewal_inference import live_scorer
        from core.frozen_raw_days import reader
        spec=event["spec"]
        raw=reader(ROOT,plan["rawCommit"]) if spec["model"]["structure"]["family"]=="expanded" else None
        scorer=live_scorer(spec["model"],spec["rule"],prior,target["date"],raw)
        assert picks=={r["raceId"]:scorer(r) for r in target["races"] if not lab.excluded(r)}
    hold()
    print("PASS renewal production verification, exact replay evidence and frozen live inference; no adoption")
if __name__=="__main__":main()
