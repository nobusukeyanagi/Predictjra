"""Persist a real rehearsal handoff in a temporary store, never R201."""
import argparse,json,tempfile
from pathlib import Path
from copy import deepcopy
from core.renewal_envelope import read_envelope
from core.renewal_handoff import stage
from core.renewal_persistence import persist
from core.renewal_session import prepare_inputs
from prepare_renewal_evidence import hold,inputs,STORE
import continuous_lab as lab
import logic_lab as old
import production_replay as projection

def main():
    p=argparse.ArgumentParser()
    for key in ("plan","boundary","proof"):p.add_argument(key,type=Path)
    a=p.parse_args();hold()
    plan,boundary,proof=[read_envelope(x) for x in (a.plan,a.boundary,a.proof)]
    seed,_,_=inputs()
    assert plan["round"]==204
    cfg=json.loads((STORE/"promotion"/"production.json").read_text())
    incumbent=seed["controls"][boundary["adoption"]["incumbentId"]]
    base={}
    for y in plan["years"]:
        t=old.bucket()
        for d in lab.read_year(plan["sourceCommit"],y):
            for r in d["races"]:
                if not lab.excluded(r):old.add(t,projection.baseline(r),r["result"])
        base[str(y)]=t
    state={"version":"continuous-v1","round":204,"reports":[]}
    bundle=stage(plan,boundary,incumbent,base,proof,state,cfg)
    with tempfile.TemporaryDirectory() as tmp:
        store=Path(tmp);(store/"promotion").mkdir()
        (store/"state.json").write_text(json.dumps(state))
        (store/"promotion"/"production.json").write_text(json.dumps(cfg))
        try:persist(store,bundle,{"pauseAfterRound":200,"renewalOperationalReady":True})
        except ValueError:pass
        else:raise AssertionError("hold failed")
        assert not (store/"rounds").exists()
        persist(store,bundle,{"pauseAfterRound":204,"renewalOperationalReady":True})
        assert json.loads((store/"state.json").read_text())["round"]==205
        assert json.loads((store/"latest.json").read_text())==bundle["report"]
        assert json.loads((store/"promotion"/"production.json").read_text())==cfg
        assert read_envelope(store/"renewal_sessions"/"204"/"handoff.json.gz")==bundle
        assert prepare_inputs(205,None,read_envelope(store/"renewal_sessions"/"204"/"boundary.json.gz"))["parents"]==boundary["parents"]
        assert not (store/"rounds"/"205").exists()
        try:persist(store,bundle,{"pauseAfterRound":None,"renewalOperationalReady":True})
        except ValueError:pass
        else:raise AssertionError("stale transaction accepted")
    hold()
    print("PASS isolated canonical persistence, hold, stale transaction, next parent handoff")
if __name__=="__main__":main()
