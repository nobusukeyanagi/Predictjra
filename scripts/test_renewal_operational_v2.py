"""Canonical integration rehearsal on immutable real trial artifacts.

Only temporary stores are written. The previous full trial supplies the
verified prediction evidence; this test does not rerun inference.
"""
import argparse
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from core.renewal_envelope import read_envelope
from core.renewal_layout import fingerprint
from core.renewal_rule_state_v2 import initialize,rule_snapshot
from core.renewal_operational_v2 import seal,with_replay
from core.renewal_round import validate_plan
from core.renewal_session import Session,prepare_inputs
from core.renewal_handoff import stage,validate
from core.renewal_persistence import persist
from core.json_io import read_json,write_json
from renewal_v2_trial import fixture,ROOT,STORE
import continuous_lab as lab
import logic_lab as old
import production_replay as projection

def reject(fn):
    try:fn()
    except (ValueError,OSError,KeyError):return
    raise AssertionError("invalid transaction accepted")

def run(root):
    originals={h:read_envelope(root/(h+"-full-plan.json.gz")) for h in "ABC"}
    seeds={h:rule_snapshot(originals[h]["layout"]["round"]-3,originals[h]["seedParents"],fixture(h)["bank"]) for h in "ABC"}
    rule_state=initialize(originals["A"]["layout"]["round"],seeds)
    cfg=read_json(STORE/"promotion"/"production.json")
    for h in "ABC":
        original=originals[h];n=original["layout"]["round"]
        summary=read_envelope(root/(h+"-full-summary.json.gz"))
        control=read_envelope(root/(h+"-control.json.gz"))
        assert summary["planDigest"]==control["planDigest"]==fingerprint(original)
        assert original["incumbentEvent"]==cfg["events"][-1]
        p=seal(original,rule_state,code_commit=original["source"])
        validate_plan(p)
        # Rebind only the already verified fixture to the expanded operational
        # metadata. All actual theory, year, source and prediction data stay fixed.
        raw={**summary,"planDigest":fingerprint(p),"planIdentity":p["identity"]}
        replay=raw.pop("independentReplay")
        boundary=with_replay(p,raw,replay)
        proof={**replay,"planIdentity":p["identity"],"boundaryDigest":fingerprint(boundary),
               "modelId":boundary["selected"]["modelId"],"productionPromoted":False}
        c=control["control"]
        incumbent={**c["record"],"spec":original["incumbentEvent"].get("spec"),
                   "predictionFingerprints":c["provenance"]["fingerprints"]}
        baseline={}
        for y in p["years"]:
            t=old.bucket()
            for d in lab.read_year(p["sourceCommit"],y):
                for r in d["races"]:
                    if not lab.excluded(r):old.add(t,projection.baseline(r),r["result"])
            baseline[str(y)]=t
        state={"version":"continuous-v1","round":n,"reports":[]}
        with TemporaryDirectory() as tmp:
            store=Path(tmp);session=Session(store/"renewal_sessions"/str(n),p)
            assert len(session.pending())==15 and Session(session.directory).plan==p
            write_json(store/"state.json",state)
            write_json(store/"promotion"/"production.json",cfg)
            bundle=stage(p,boundary,incumbent,baseline,proof,state,cfg)
            assert bundle["decision"]["status"]=="not_qualified" and bundle["production"]==cfg
            assert list(bundle["plan"]["specs"])==[t["id"] for t in sorted(
                (t for m in p["layout"]["models"] for t in m["theories"]),key=lambda t:t["number"])]
            assert bundle["report"]["candidateCount"]==108
            reject(lambda:persist(store,bundle,{"renewalOperationalReady":True,"pauseAfterRound":n-1}))
            assert not (store/"rounds").exists()
            persist(store,bundle,{"renewalOperationalReady":True,"pauseAfterRound":n})
            saved=read_envelope(session.directory/"boundary.json.gz")
            assert prepare_inputs(n+1,None,saved)["rule_state"]==boundary["ruleState"]
            assert read_json(store/"latest.json")==bundle["report"]
            assert read_json(store/"state.json")["round"]==n+1
            assert read_json(store/"promotion"/"production.json")==cfg
            assert not (store/"rounds"/str(n+1)).exists()
            reject(lambda:persist(store,bundle,{"renewalOperationalReady":True,"pauseAfterRound":None}))
            corrupt=deepcopy(bundle);corrupt["boundary"]["ruleState"]["nextRound"]+=1
            reject(lambda:validate(corrupt,state,cfg))
            rule_state=saved["ruleState"]
        print("PASS v2 canonical report, hold, handoff, persistence",h,n,flush=True)
if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--inputs",type=Path,default=Path("trial-input"))
    run(a.parse_args().inputs)
