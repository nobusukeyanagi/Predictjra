"""Invoke the actual coordinator on verified real fixture artifacts in a temp store."""
import argparse,json,tempfile,os
from pathlib import Path
from unittest.mock import patch
from core.renewal_envelope import read_envelope
from core.renewal_session import Session
from prepare_renewal_evidence import hold,inputs,STORE
import renewal_operational as op
import promotion_gate as gate

def main():
    p=argparse.ArgumentParser()
    for k in ("plan","boundary","workers"):p.add_argument(k,type=Path)
    a=p.parse_args();hold()
    plan=read_envelope(a.plan);boundary=read_envelope(a.boundary)
    assert plan["round"]==boundary["round"]==204
    seed,_,_=inputs()
    cfg=gate.config();current=gate.comparison_incumbent(cfg)
    row=seed["controls"][current["id"]]
    control={"record":{"id":current["id"],"yearly":row["yearly"]},
             "provenance":{"fingerprints":row["predictionFingerprints"]}}
    state={"version":"continuous-v1","round":204,"reports":[]}
    with tempfile.TemporaryDirectory() as tmp:
        store=Path(tmp);(store/"promotion").mkdir()
        (store/"state.json").write_text(json.dumps(state))
        (store/"promotion"/"production.json").write_text(json.dumps(cfg))
        session=Session(store/"renewal_sessions"/"204",plan)
        for path in a.workers.rglob("*.json.gz"):
            env=read_envelope(path);session.accept(env["result"]["modelId"],env)
        assert not session.pending()
        original=op.read_json
        def read(path,*args,**kw):
            if Path(path)==op.ROOT/"scripts/research_maintenance.json":
                return {"pauseAfterRound":204,"renewalOperationalReady":True}
            return original(path,*args,**kw)
        with patch.multiple(op,STORE=store,guard=lambda:state,read_json=read,out=lambda *a:None):
            op.complete(session,boundary,control,state,current)
        assert json.loads((store/"state.json").read_text())["round"]==205
        assert read_envelope(store/"renewal_sessions"/"204"/"boundary.json.gz")==boundary
        assert not (store/"rounds"/"205").exists()
        if not boundary["adoption"]["qualified"]:
            assert json.loads((store/"promotion"/"production.json").read_text())==cfg
    hold()
    print("PASS actual coordinator: independent replay, stage, persistence, handoff; canonical hold unchanged")
if __name__=="__main__":main()
