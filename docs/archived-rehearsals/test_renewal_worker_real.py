"""Real-data worker smoke test. Never creates an actual R201 plan/report."""
import argparse,json,gzip
from pathlib import Path
from core.renewal_generation import generate
from core.renewal_worker import evaluate_model
from core.json_io import atomic_write_bytes
from core.renewal_layout import fingerprint
from prepare_renewal_evidence import hold,inputs,STORE,ROOT

def main():
    p=argparse.ArgumentParser();p.add_argument("group",choices=("maintain","improve","explore"))
    p.add_argument("output",type=Path);p.add_argument("cache",type=Path);a=p.parse_args()
    hold()
    seed,_,_=inputs()
    initial=json.loads((STORE/"renewal_initial_parents.json").read_text())
    # Fictional future-cycle fixture, not the R201 layout; do not persist it.
    model=next(m for m in generate(204,initial["parents"])["models"] if m["group"]==a.group and m["role"]=="score")
    kw=dict(source_commit=seed["sourceCommit"],raw_commit=seed["rawCommit"],years=tuple(seed["developmentYears"]+seed["checkYears"]),root=ROOT,cache=a.cache)
    result=evaluate_model(model["model"],model["theories"],**kw)
    assert len(result["records"])==12
    assert all(len(result["coverage"][str(y)])==seed["ranked"][0]["yearly"][str(y)]["n"] for y in kw["years"])
    replay=evaluate_model(model["model"],model["theories"],**kw)
    assert replay==result
    hold()
    atomic_write_bytes(a.output,gzip.compress(json.dumps({"digest":fingerprint(result),"payload":result},separators=(",",":")).encode(),compresslevel=3,mtime=0))
    print("PASS 12-rule actual data worker and exact cache replay",a.group,flush=True)
if __name__=="__main__":main()
