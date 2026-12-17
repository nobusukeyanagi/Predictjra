"""Compare serial and concurrent histogram fits on frozen real race inputs."""
from pathlib import Path
from time import perf_counter
from unittest.mock import patch
import numpy as np
import continuous_lab as lab
import raw_racing_research as raw
from core.renewal_envelope import read_envelope
from core.frozen_raw_days import reader

ROOT=Path(__file__).resolve().parents[1]

def main():
    if not raw.parallel_fit_available():
        raise RuntimeError("Four effective CPUs and the frozen two-thread environment are required")
    plan=read_envelope(ROOT/"data/history_cache/continuous_lab/renewal_sessions/300/plan.json.gz")
    days=[d for d in lab.read_year(plan["sourceCommit"],2022) if lab.complete_day(d)][:48]
    assert len(days)==48
    mapping={d["date"]:d["races"] for d in sorted(days,key=lambda d:d["date"])}
    config={**raw.configuration(300),"algorithm":"histogram","source":"raw",
            "featureMode":"all","window":22000,"refit":8,"iterations":55,"leaves":12}
    original=raw.fit_index_pair
    def run(parallel):
        count=0
        fit_seconds=0.
        def fit(c,x,w,p):
            nonlocal count,fit_seconds
            start=perf_counter()
            result=original(c,x,w,p,parallel=parallel)
            fit_seconds+=perf_counter()-start
            count+=1
            return result
        start=perf_counter()
        with patch.object(raw,"fit_index_pair",fit):
            entries=list(raw.walk_forward_index_scores(config,mapping,reader(ROOT,plan["rawCommit"])))
        return entries,count,fit_seconds,perf_counter()-start
    serial,ns,ts,es=run(False)
    concurrent,np_,tp,ep=run(True)
    assert ns==np_ and ns>=2
    assert any(e["probabilities"] is not None for e in serial)
    assert serial==concurrent, "Concurrent fit changed canonical scores or race coverage"
    print("PASS real frozen expanded scores",len(serial),"races",ns,"refits",
          "serial fit seconds",round(ts,3),"concurrent fit seconds",round(tp,3),
          "serial total",round(es,3),"concurrent total",round(ep,3),flush=True)
    if tp>=ts:
        raise RuntimeError("Concurrent fitting did not improve measured fit time on this runner")

if __name__=="__main__":main()
