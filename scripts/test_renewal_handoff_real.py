"""Validate an isolated R204 handoff using actual completed research artifacts."""
import argparse,json,tempfile
from pathlib import Path
from copy import deepcopy
from core.renewal_envelope import read_envelope,write_envelope
from core.renewal_handoff import stage,validate
from core.renewal_layout import fingerprint
from prepare_renewal_evidence import hold,inputs,ROOT,STORE
import continuous_lab as lab
import logic_lab as old
import production_replay as projection

def rejects(fn):
    try:fn()
    except ValueError:return
    raise AssertionError("invalid handoff accepted")

def main():
    p=argparse.ArgumentParser()
    for key in ("plan","boundary","proof"):p.add_argument(key,type=Path)
    a=p.parse_args();hold()
    plan,boundary,proof=[read_envelope(x) for x in (a.plan,a.boundary,a.proof)]
    seed,_,_=inputs()
    assert plan["round"]==204 and plan["sourceCommit"]==seed["sourceCommit"] and plan["rawCommit"]==seed["rawCommit"]
    cfg=json.loads((STORE/"promotion"/"production.json").read_text())
    incumbent=seed["controls"][boundary["adoption"]["incumbentId"]]
    baseline={}
    for y in plan["years"]:
        t=old.bucket()
        for d in lab.read_year(plan["sourceCommit"],y):
            for r in d["races"]:
                if not lab.excluded(r):old.add(t,projection.baseline(r),r["result"])
        baseline[str(y)]=t
    state={"version":"continuous-v1","round":204,"reports":["data/history_cache/continuous_lab/rounds/203/report.json"]}
    bundle=stage(plan,boundary,incumbent,baseline,proof,state,cfg)
    assert bundle["decision"]["status"]=="not_qualified" and bundle["production"]==cfg
    assert bundle["heat"]=="A" and bundle["nextHeat"]=="B" and bundle["nextState"]["round"]==205
    assert bundle["report"]["candidateCount"]==108
    for role in ("score","stability","expansion"):
        assert [x["modelId"] for x in bundle["boundary"]["parents"][role][1:]]==[x["modelId"] for x in plan["parents"][role][1:]]
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/"handoff.json.gz"
        write_envelope(path,bundle);assert validate(read_envelope(path),state,cfg)==bundle
    rejects(lambda:validate(bundle,{**state,"round":205},cfg))
    rejects(lambda:validate(bundle,state,{**cfg,"events":[]}))
    corrupt=deepcopy(bundle);corrupt["nextState"]["round"]=206
    rejects(lambda:validate(corrupt,state,cfg))
    rejects(lambda:stage(plan,boundary,incumbent,baseline,proof,{**state,"round":201},cfg))
    rejects(lambda:stage(plan,boundary,incumbent,baseline,proof,state,cfg,verified_event={"id":"unapproved"}))
    hold()
    print("PASS verified atomic-shaped handoff, non-adoption, heat rotation, stale and tampered bundle rejection")
if __name__=="__main__":main()
