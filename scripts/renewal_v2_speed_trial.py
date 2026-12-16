"""Replay the previous approved trial rule bank with optimized generation.
A mismatch is a hard failure. Timing is evidence, not a promised SLA.
"""
import argparse
import json
import math
from pathlib import Path
from time import perf_counter
from renewal_v2_trial import fixture,path,ROOT
from core.renewal_envelope import read_envelope,write_envelope
from core.renewal_layout import fingerprint
from core.renewal_rule_round_v2 import actual_bank

def main():
    p=argparse.ArgumentParser();p.add_argument("heat",choices=("A","B","C"))
    p.add_argument("--inputs",type=Path,default=Path("trial-input"))
    p.add_argument("--out",type=Path,default=Path("trial-output"))
    p.add_argument("--cache",type=Path,default=Path("trial-cache"))
    a=p.parse_args();f=fixture(a.heat)
    old=read_envelope(path(a.inputs,a.heat,"plan"))
    if old["fixture"]!=fingerprint(f) or old["productionPromoted"] is not False:
        raise ValueError("invalid prior trial plan")
    started=perf_counter()
    bank,evidence=actual_bank(f["round"],old["layout"]["models"],old["seedParents"]["parents"],
                              [r["rule"] for r in f["bank"]],source=f["source"],raw=f["raw"],root=ROOT,cache=a.cache)
    # Exact rule IDs, order, values, changes, flags and actual groups must match.
    previous=old["layout"]["ruleBank"]
    if bank!=previous:
        differences=[]
        for i,(before,after) in enumerate(zip(previous,bank)):
            if before==after:continue
            fields={k:{"old":before.get(k),"new":after.get(k)} for k in sorted(set(before)|set(after)) if before.get(k)!=after.get(k)}
            if "change" in fields:
                fields["change"]["delta"]=after["change"]-before["change"]
            differences.append({"slot":i+1,"fields":fields})
        diagnostic={"heat":a.heat,"oldDigest":fingerprint(previous),"newDigest":fingerprint(bank),
                    "differences":differences,"oldBank":previous,"newBank":bank,
                    "generationEvidence":evidence,"productionPromoted":False}
        write_envelope(path(a.out,a.heat,"speed-mismatch"),diagnostic)
        print("RULE BANK DIAGNOSTIC",json.dumps(differences,ensure_ascii=False,sort_keys=True),flush=True)
        # No tolerance, acceptance override or silent fallback: keep the
        # identity gate strict. Diagnose the numerical/semantic difference.
        raise ValueError("optimized generation changed rule bank")
    if evidence["coverage"]!=old["generationEvidence"]["coverage"] or evidence["sample"]!=old["generationEvidence"]["sample"]:
        raise ValueError("optimized generation changed coverage")
    result={"heat":a.heat,"rules":len(bank),"bankDigest":fingerprint(bank),"elapsedSeconds":round(perf_counter()-started,3),
            "generationEvidence":evidence,"productionPromoted":False}
    write_envelope(path(a.out,a.heat,"speed"),result)
    print("PASS optimized bank",result,flush=True)
if __name__=="__main__":main()
