"""Replay historical champion fingerprints against the new common adapter.
Uses immutable report commits, never main state writes or production activation.
"""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import numpy as np
import continuous_lab as lab
import logic_lab as old
from core.renewal_inference import replay
from core.renewal_rule_policy import canonical_rule, rule_id, mutate
from core.renewal_legacy_rules import KIND, predict, wrap
from core.prediction_fingerprint import PredictionFingerprint
from core.frozen_raw_days import reader
from core.renewal_generation import theory_id
import random

ROOT=Path(__file__).resolve().parents[1]

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--round",type=int,required=True)
    p.add_argument("--native",action="store_true",help="Use immutable historical v1 semantics")
    args=p.parse_args()
    report=json.loads((ROOT/"data/history_cache/continuous_lab/rounds"/str(args.round)/"report.json").read_text())
    winner=report["champion"]
    spec=winner["spec"];model=spec["model"];legacy=spec["rule"]
    rule=legacy if args.native else canonical_rule(legacy)
    assert winner["id"]==theory_id(model,legacy)
    if not args.native:assert canonical_rule(rule)==rule
    years=report["developmentYears"]+report["checkYears"]
    days=[d for y in years for d in lab.read_year(report["sourceCommit"],y)]
    picks=replay(model,rule,days,reader(ROOT,report["rawCommit"]))
    totals={};fps={}
    for d in sorted(days,key=lambda d:d["date"]):
        day=d["date"];y=day[:4]
        t=totals.setdefault(y,old.bucket());fp=fps.setdefault(y,PredictionFingerprint())
        for r in d["races"]:
            if lab.excluded(r):continue
            rid=r["raceId"];pred=picks[rid]
            old.add(t,pred,r["result"]);fp.add(day,rid,pred)
    assert totals==winner["yearly"],"settlement totals changed"
    assert {y:f.value() for y,f in fps.items()}==winner["predictionFingerprints"],"historical predictions changed"
    print("PASS historical champion R"+str(args.round),sum(f.count for f in fps.values()),"races",rule.get("kind","portable-v1"),flush=True)

if __name__=="__main__":main()
