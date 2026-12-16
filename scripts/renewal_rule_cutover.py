"""Build the live R267 seed from R264–266 without creating a research plan."""
import argparse
from pathlib import Path
from core.renewal_layout import fingerprint,heat_for_round,RESEARCH_YEARS
from core.renewal_envelope import read_envelope,write_envelope
from core.renewal_rule_state_v2 import initialize,rule_snapshot
from core.renewal_rule_policy import canonical_rule,rule_id
from core.renewal_generation import model_id,theory_id
from core.renewal_rule_round_v2 import theories,select_from_workers
from core.renewal_worker import evaluate_model
from core.research_runtime import identity
from core.renewal_rule_cutover import VERSION,verify_seed
from core.json_io import read_json,write_json

ROOT=Path(__file__).resolve().parents[1]
STORE=ROOT/"data/history_cache/continuous_lab"
N=267
ROUNDS=dict(zip("ABC",range(N-3,N)))

def hold():
    cfg=read_json(ROOT/"scripts/research_maintenance.json")
    state=read_json(STORE/"state.json");latest=read_json(STORE/"latest.json")
    assert state["round"]==N and latest["round"]==N-1 and cfg["pauseAfterRound"]==N-1
    assert cfg["renewalOperationalReady"] is True
    assert not (STORE/"renewal_sessions"/str(N)).exists() and not (STORE/"rounds"/str(N)).exists()
    assert latest==read_json(STORE/"rounds"/str(N-1)/"report.json")
    return cfg

def fixture(heat):
    hold();n=ROUNDS[heat]
    report=read_json(STORE/"rounds"/str(n)/"report.json")
    boundary=read_envelope(STORE/"renewal_sessions"/str(n)/"boundary.json.gz")
    assert report["round"]==boundary["round"]==n and heat_for_round(n)==heat
    assert report["renewalBoundaryDigest"]==fingerprint(boundary)
    assert report["planIdentity"]==boundary["planIdentity"] and report["developmentYears"]==list(RESEARCH_YEARS)
    models={};rules={};native={}
    for row in report["ranked"]:
        model=row["spec"]["model"];rule=canonical_rule(row["spec"]["rule"])
        mid=model_id(model);rid=rule_id(rule)
        models.setdefault(mid,model);rules.setdefault(rid,rule)
        assert mid==row["modelId"]
        native.setdefault(mid,{})[theory_id(model,rule)]={str(y):row["yearly"][str(y)] for y in RESEARCH_YEARS}
    assert len(models)==9 and len(report["ranked"])==108
    return {"round":n,"heat":heat,"models":[models[k] for k in sorted(models)],"bank":[{"id":k,"rule":rules[k]} for k in sorted(rules)],
            "source":report["sourceCommit"],"raw":report["rawCommit"],"reportDigest":fingerprint(report),
            "boundaryDigest":fingerprint(boundary),"native":native,"runtime":identity(ROOT)}

def worker(heat,slot,out):
    f=fixture(heat);model=f["models"][slot];mid=model_id(model)
    result=evaluate_model(model,theories(model,[r["rule"] for r in f["bank"]]),
        source_commit=f["source"],raw_commit=f["raw"],years=list(RESEARCH_YEARS),root=ROOT,cache=ROOT/".ci-cutover-cache")
    assert result["runtime"]==f["runtime"]
    for tid,yearly in f["native"][mid].items():
        assert result["records"][tid]["yearly"]==yearly, "historical candidate settlement changed"
    write_envelope(out/f"{heat}-{slot}.json.gz",{"fixture":fingerprint(f),"result":result})
    print("PASS cutover seed model",heat,slot,len(f["bank"]),flush=True)

def finish(inputs,out):
    cfg=hold()
    assert cfg.get("renewalRuleV2Pending") is True and cfg.get("renewalRuleV2Ready") is not True
    selections={};snapshots={};sources={}
    for h in "ABC":
        f=fixture(h);workers={}
        for i in range(9):
            e=read_envelope(inputs/f"{h}-{i}.json.gz")
            assert e["fixture"]==fingerprint(f)
            w=e["result"];mid=w["modelId"]
            assert mid not in workers and w["runtime"]==f["runtime"]
            for tid,yearly in f["native"][mid].items():assert w["records"][tid]["yearly"]==yearly
            workers[mid]=w
        sel=select_from_workers(f["bank"],f["models"],workers,years=list(RESEARCH_YEARS),source=f["source"],raw=f["raw"],initial=True)
        snapshots[h]=rule_snapshot(f["round"],sel,f["bank"]);selections[h]=sel
        sources[h]={k:f[k] for k in ("round","source","raw","reportDigest","boundaryDigest")}
        print("PASS seed parents",h,f["round"],sel["parentIds"],flush=True)
    prior=read_envelope(STORE/"renewal_sessions"/str(N-1)/"boundary.json.gz")
    seed={"version":VERSION,"priorBoundaryDigest":fingerprint(prior),"ruleState":initialize(N,snapshots),
          "selections":selections,"sources":sources,"runtime":identity(ROOT)}
    verify_seed(STORE,N,prior,seed)
    write_envelope(out,seed)

def activate(seed_path):
    cfg=hold();assert cfg.get("renewalRuleV2Pending") is True and cfg.get("renewalRuleV2Ready") is not True
    prior=read_envelope(STORE/"renewal_sessions"/str(N-1)/"boundary.json.gz")
    seed=verify_seed(STORE,N,prior,read_envelope(seed_path))
    assert seed["runtime"]==identity(ROOT)
    write_envelope(STORE/"renewal_rule_v2_seed.json.gz",seed)
    cfg.update(renewalRuleV2Ready=True,renewalRuleV2Pending=False,renewalRuleV2StartRound=N)
    write_json(ROOT/"scripts/research_maintenance.json",cfg)
    hold()
    print("VERIFIED V2 READY; R267 remains held",flush=True)

def main():
    p=argparse.ArgumentParser();p.add_argument("stage",choices=("worker","finish","activate"))
    p.add_argument("--heat",choices=tuple("ABC"));p.add_argument("--slot",type=int,choices=range(9))
    p.add_argument("--inputs",type=Path,default=Path("cutover-input"));p.add_argument("--out",type=Path,default=Path("cutover-output"))
    a=p.parse_args()
    if a.stage=="worker":worker(a.heat,a.slot,a.out)
    elif a.stage=="finish":finish(a.inputs,a.out/"seed.json.gz")
    else:activate(a.inputs/"seed.json.gz")
if __name__=="__main__":main()
