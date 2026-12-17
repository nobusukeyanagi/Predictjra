"""Verify race-level feature reuse against the previous source on frozen inputs."""
from pathlib import Path
from time import perf_counter
import subprocess,types
from unittest.mock import patch
import numpy as np
import continuous_lab as lab
import raw_racing_research as raw
import index_research as current
from core.renewal_envelope import read_envelope
from core.frozen_raw_days import reader

ROOT=Path(__file__).resolve().parents[1]

def main():
    previous=types.ModuleType("previous_index_research")
    source=subprocess.check_output(["git","show","HEAD:scripts/index_research.py"],cwd=ROOT)
    exec(compile(source,"previous_index_research.py","exec"),previous.__dict__)
    plan=read_envelope(ROOT/"data/history_cache/continuous_lab/renewal_sessions/300/plan.json.gz")
    days=[d for d in lab.read_year(plan["sourceCommit"],2022) if lab.complete_day(d)][:40]
    assert len(days)==40
    frozen=reader(ROOT,plan["rawCommit"])
    # Preload input once, then exercise both implementations on identical chronology.
    day_raw={d["date"]:frozen(d["date"]) for d in days}
    def run(module):
        context=module.Context()
        times=0.;count=0;vectors=[]
        history={}
        config=raw.configuration(300)["index"]
        for d in days:
            day=d["date"];completed=[]
            for race in d["races"]:
                hs=(race.get("modelMeta") or {}).get("indexDetail",{}).get("horses",[])
                if hs and not lab.excluded(race):
                    vectors.extend(module.recalculate(day,race,hs,history,config,raw.raw.name))
            for rec in day_raw[day].values():
                if rec.get("conflicts"):continue
                rows=list(rec.get("rows",{}).values())
                start=perf_counter()
                enriched=context.enrich(rows,day)
                times+=perf_counter()-start
                completed.extend(enriched)
                for r in enriched:
                    if r.get("horse_name") and r.get("horse_id") and raw.raw.integer(r.get("finish_position")) is not None:
                        history.setdefault(raw.raw.name(r["horse_name"]),[]).append(r)
                count+=len(enriched)
            context.update(completed)
        return np.asarray(vectors,dtype=float),times,count
    a,ta,na=run(previous);b,tb,nb=run(current)
    assert na==nb and na>1000 and len(a)>1000
    assert np.array_equal(a,b,equal_nan=True),"Recalculated index features differ"
    assert np.isfinite(a).any()
    # Real walk-forward comparison also covers scores, runner ordering and class transitions.
    mapping={d["date"]:d["races"] for d in days}
    cfg={**raw.configuration(300),"algorithm":"histogram","source":"recalculated",
         "raceClassMode":"transition","window":22000,"refit":8,"iterations":55,"leaves":12}
    def scores(module):
        with patch.object(raw,"ix",module):
            return list(raw.walk_forward_index_scores(cfg,mapping,reader(ROOT,plan["rawCommit"])))
    x=scores(previous);y=scores(current)
    assert x==y and any(r["probabilities"] is not None for r in x)
    print("PASS identical indices and canonical scores",na,"historical rows",len(x),"races",
          "old enrich seconds",round(ta,3),"new enrich seconds",round(tb,3),flush=True)
    if tb>=ta:raise RuntimeError("No measured enrichment speedup")

if __name__=="__main__":main()
