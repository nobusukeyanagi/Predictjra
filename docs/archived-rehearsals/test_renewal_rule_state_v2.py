"""Real artifact rehearsal: three heat handoffs, restart and rejection tests."""
import argparse
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from core.renewal_envelope import read_envelope
from core.renewal_layout import fingerprint
from core.renewal_rule_state_v2 import initialize, inputs, rule_snapshot, stage, recover

def reject(fn):
    try:fn()
    except (ValueError,OSError,EOFError,KeyError):return
    raise AssertionError("invalid transaction accepted")

def run(root):
    plans={h:read_envelope(root/(h+"-full-plan.json.gz")) for h in "ABC"}
    results={h:read_envelope(root/(h+"-full-summary.json.gz")) for h in "ABC"}
    # Seed using the entire previous bank from the same fixed historical report,
    # not the new round's generated rules.
    from renewal_v2_trial import fixture
    seeds={h:rule_snapshot(plans[h]["layout"]["round"]-3,plans[h]["seedParents"],fixture(h)["bank"]) for h in "ABC"}
    state=initialize(plans["A"]["layout"]["round"],seeds)
    with TemporaryDirectory() as tmp:
        for h in "ABC":
            p,r=plans[h],results[h]; n=p["layout"]["round"]
            before=deepcopy(state); path=Path(tmp)/(h+".json.gz")
            assert inputs(state,n)["parents"]==p["seedParents"]["parents"]
            envelope=stage(path,state,p,r)
            assert stage(path,state,p,r)==envelope
            after=recover(path,state,p,r)
            assert after["nextRound"]==n+1
            assert all(after["heats"][other]==before["heats"][other] for other in "ABC" if other!=h)
            assert after["heats"][h]["parentIds"]==r["parentRules"]["parentIds"]
            assert state==before
            reject(lambda:recover(path,after,p,r))
            bad=deepcopy(r);bad["independentReplay"]["exactPicksVerified"]-=1
            reject(lambda:stage(path,state,p,bad))
            bad=deepcopy(r);bad["adoption"]["qualified"]=True
            reject(lambda:stage(path,state,p,bad))
            raw=path.read_bytes();path.write_bytes(raw[:len(raw)//2])
            reject(lambda:recover(path,state,p,r))
            path.write_bytes(raw)
            assert recover(path,state,p,r)==after
            state=after
            print("PASS heat handoff/restart",h,n,fingerprint(state),flush=True)
    assert state["nextRound"]==plans["C"]["layout"]["round"]+1

if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--inputs",type=Path,default=Path("trial-input"))
    run(a.parse_args().inputs)
