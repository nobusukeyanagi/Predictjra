"""Build actual legacy and v2 public dashboard JSON from the isolated store."""
import argparse, json, shutil, statistics
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from core.renewal_envelope import read_envelope,write_envelope
from core.json_io import write_json,read_json
from core.renewal_layout import fingerprint
import build_lab_dashboard as dashboard
from renewal_v2_trial import ROOT,STORE

def run(base,out):
    old=dashboard.build()
    assert old["renewal"].get("ruleMode")!="shared-v2"
    write_json(out/"legacy.json",old)
    timings=[]
    with TemporaryDirectory() as tmp:
        target=Path(tmp)
        # Read-only historical directories; new rounds and mutable records
        # are written in independent paths rather than symlink targets.
        for p in STORE.iterdir():
            if p.name not in ("rounds","renewal_sessions","promotion","latest.json","state.json"):
                (target/p.name).symlink_to(p,target_is_directory=p.is_dir())
        for name in ("rounds","renewal_sessions"):
            d=target/name;d.mkdir()
            for p in (STORE/name).iterdir():
                if p.is_dir() and p.name.isdigit() and int(p.name)<246:
                    (d/p.name).symlink_to(p,target_is_directory=True)
        promo=target/"promotion";promo.mkdir()
        for p in (STORE/"promotion").iterdir():
            if p.name not in ("production.json","summary.json","decisions"):
                (promo/p.name).symlink_to(p,target_is_directory=p.is_dir())
        decisions=promo/"decisions";decisions.mkdir()
        for p in (STORE/"promotion"/"decisions").glob("*.json"):
            if p.stem.isdigit() and int(p.stem)<246:(decisions/p.name).symlink_to(p)
        for h in "ABC":
            p=read_envelope(base/f"{h}-plan.json.gz")
            b=read_envelope(base/f"{h}-handoff.json.gz");n=b["round"]
            assert b["planIdentity"]==p["identity"]
            rp=target/"rounds"/str(n);sp=target/"renewal_sessions"/str(n)
            write_json(rp/"plan.json",b["plan"]);write_json(rp/"report.json",b["report"])
            write_envelope(sp/"plan.json.gz",p);write_envelope(sp/"boundary.json.gz",b["boundary"])
            write_json(decisions/f"{n}.json",b["decision"])
            write_json(promo/"production.json",b["production"]);write_json(promo/"summary.json",b["decision"])
            write_json(target/"latest.json",b["report"]);write_json(target/"state.json",b["nextState"])
            timings.append(read_json(base/f"{h}-timing.json"))
        with patch.object(dashboard,"STORE",target):
            public=dashboard.build()
        assert public["renewal"]["ruleMode"]=="shared-v2"
        assert public["renewal"]["ruleModeFirstCompleted"]==246 and public["round"]==249
        assert len(public["comparison"]["candidates"])==108
        assert len(public["renewal"]["parentRules"])==3
        assert all(public["renewal"]["parentRules"][h][r]["metric"] is not None for h in "ABC" for r in ("score","stability","expansion"))
        assert all(c.get("ruleSlot") in range(1,13) for c in public["comparison"]["candidates"])
        write_json(out/"v2.json",public)
    averages={k:statistics.fmean(t[k] for t in timings) for k in ("computeCriticalPathSeconds","elapsedWithSchedulingSeconds")}
    summary={"heats":timings,"averages":averages,"targetSeconds":840,
             "computeTargetMet":averages["computeCriticalPathSeconds"]<=840,
             "elapsedTargetMet":averages["elapsedWithSchedulingSeconds"]<=840}
    write_json(out/"timing-summary.json",summary)
    print("TIMING SUMMARY",json.dumps(summary),flush=True)

if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--inputs",type=Path,default=Path("trial-input"));a.add_argument("--out",type=Path,default=Path("trial-output"));p=a.parse_args();run(p.inputs,p.out)
