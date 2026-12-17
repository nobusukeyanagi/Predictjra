"""Reproduce the selected theory of the completed isolated round.

No real R201 report, adoption event or publication. Original rehearsal
artifacts are verified by their immutable plan and worker digests.
"""
import argparse,json
from pathlib import Path
from core.renewal_round import read_envelope,write_envelope,validate_plan
from core.renewal_layout import fingerprint
from core.renewal_inference import verify_replay,live_scorer
from core.frozen_raw_days import reader
from core.renewal_generation import model_id
from prepare_renewal_evidence import hold,ROOT
import continuous_lab as lab

def main():
    p=argparse.ArgumentParser();p.add_argument("plan",type=Path);p.add_argument("report",type=Path);p.add_argument("workers",type=Path);p.add_argument("output",type=Path);a=p.parse_args()
    hold()
    plan=read_envelope(a.plan);validate_plan(plan)
    result=read_envelope(a.report)
    assert plan["round"]==result["round"]==204 and result["planIdentity"]==plan["identity"]
    winner=result["selected"];mid=winner["modelId"]
    model=plan["tasks"][mid]["model"];rule=winner["bestRule"]
    env=read_envelope(a.workers/(mid+".json.gz"));payload=env["result"]
    assert env["planIdentity"]==plan["identity"] and fingerprint(payload)==result["workerDigests"][mid]
    expected=payload["records"][winner["id"]]
    days=[d for y in plan["years"] for d in lab.read_year(plan["sourceCommit"],y)]
    raw_reader=reader(ROOT,plan["rawCommit"])
    evidence=verify_replay(model,rule,days,expected,raw_reader)
    # Verify live-style scoring at the last complete date against its
    # historical research prediction, while excluding that date's labels.
    target=days[-1];prior=days[:-1]
    scorer=live_scorer(model,rule,prior,target["date"],raw_reader)
    y=target["date"][:4];indices={rid:i for i,rid in enumerate(expected["coverage"][y])}
    for race in target["races"]:
        if lab.excluded(race):continue
        p=scorer(race);i=indices[str(race["raceId"])]
        assert [*p["axes"],*p["opponents"]]==expected["predictions"][y][i]
    evidence.update({"sourceRun":49476217435,"planIdentity":plan["identity"],"boundaryDigest":fingerprint(result),"modelId":model_id(model),"liveTarget":target["date"],"productionPromoted":False})
    write_envelope(a.output,evidence)
    hold()
    print("PASS selected theory independent replay and live scoring",evidence["exactPicksVerified"],flush=True)
if __name__=="__main__":main()
