"""Parallel retained-model oracle. Each process owns one score stream.
Only scalar distances leave a worker; no pickle of large training datasets
crosses between workers. Deterministic selection and full coverage preserved.
"""
from concurrent.futures import ProcessPoolExecutor
from copy import deepcopy
from functools import lru_cache
from multiprocessing import get_context
from pathlib import Path
from time import perf_counter
import math
import numpy as np
from .renewal_worker import evaluate_model,prepare_prediction,predict_prepared
from .renewal_layout import RESEARCH_YEARS,fingerprint
from .renewal_rule_policy import sample_races,rule_id
from select_renewal_parents import encode,rule_difference

class LocalOracle:
    def __init__(self,model,source,raw,root,cache):
        self.contexts=[]
        def capture(day,race,entry,hs):
            self.contexts.append(prepare_prediction(model,day,race,entry,hs))
        result=evaluate_model(model,[],source_commit=source,raw_commit=raw,years=RESEARCH_YEARS,
                              root=root,cache=cache,score_capture=capture)
        self.coverage=result["coverage"]
        self.sample=sample_races(self.coverage)
        expected=[str(r) for y in RESEARCH_YEARS for r in self.coverage[str(y)]]
        if [str(c["race"]["raceId"]) for c in self.contexts]!=expected:
            raise ValueError("retained score coverage mismatch")
        chosen={str(r) for rows in self.sample.values() for r in rows}
        self.indices=np.asarray([i for i,r in enumerate(expected) if r in chosen],dtype=np.int32)
        self.rest=np.asarray([i for i,r in enumerate(expected) if r not in chosen],dtype=np.int32)
        self.rules={}
        self.full={}
        self.samples={}
    def get(self,rule,stage):
        key=rule_id(rule)
        self.rules.setdefault(key,deepcopy(rule))
        rule=self.rules[key]
        if stage=="sample":
            if key in self.full:
                a,b=self.full[key]
                return a[self.indices],b[self.indices]
            if key not in self.samples:
                self.samples[key]=self.predict(rule,self.indices)
            return self.samples[key]
        if stage!="full":raise ValueError("invalid stage")
        if key not in self.full:
            if key not in self.samples:
                self.full[key]=self.predict(rule,range(len(self.contexts)))
            else:
                # Reuse sample predictions exactly; compute only missing rows.
                a,b=self.samples[key]
                x,y=self.predict(rule,self.rest)
                axes=np.empty((len(self.contexts),2),dtype=a.dtype)
                masks=np.empty(len(self.contexts),dtype=b.dtype)
                axes[self.indices]=a;masks[self.indices]=b
                axes[self.rest]=x;masks[self.rest]=y
                self.full[key]=(axes,masks)
        return self.full[key]
    def predict(self,rule,indices):
        rows=[]
        for i in indices:
            p=predict_prepared(self.contexts[int(i)],[rule])[0]
            rows.append([*p["axes"],*p["opponents"]])
        if not rows:
            return np.empty((0,2),dtype=np.int16),np.empty(0,dtype=np.uint64)
        return encode(rows)
    def distance(self,a,b,stage):
        return rule_difference(self.get(a,stage),self.get(b,stage))

_LOCAL=None
def init_worker(model,source,raw,root,cache):
    global _LOCAL
    _LOCAL=LocalOracle(model,source,raw,Path(root),Path(cache))

def ready():
    return _LOCAL.coverage,_LOCAL.sample

def distance(a,b,stage):
    return _LOCAL.distance(a,b,stage)

class ParallelOracle:
    def __init__(self,models,*,source,raw,root,cache):
        if len(models)!=3:raise ValueError("three retained models required")
        self.started=perf_counter()
        self.pools=[]
        try:
            for i,m in enumerate(models):
                # Separate cache directories avoid concurrent pruning.
                pool=ProcessPoolExecutor(max_workers=1,mp_context=get_context("spawn"),initializer=init_worker,
                    initargs=(m,source,raw,str(root),str(cache/"retained"/str(i))))
                self.pools.append(pool)
            futures=[pool.submit(ready) for pool in self.pools]
            rows=[f.result() for f in futures]
            self.coverage,self.sample=rows[0]
            if any(x!=rows[0] for x in rows):raise ValueError("retained models have different coverage")
            self.prepareSeconds=perf_counter()-self.started
        except BaseException:
            self.close()
            raise
        self.rules={}
        self.pairs={}
        self.hits=0
        self.misses=0
    def __call__(self,a,b,stage):
        if stage not in ("sample","full"):raise ValueError("invalid stage")
        ka,kb=rule_id(a),rule_id(b)
        # Match the reference oracle's registration order, even when a
        # comparison is already cached or the effective IDs are equal.
        self.rules.setdefault(ka,deepcopy(a))
        self.rules.setdefault(kb,deepcopy(b))
        if ka==kb:return 0.
        ka,kb=sorted((ka,kb))
        key=(ka,kb,stage)
        if key in self.pairs:
            self.hits+=1
            return self.pairs[key]
        self.misses+=1
        # Run the three independent model comparisons concurrently.
        futures=[pool.submit(distance,self.rules[ka],self.rules[kb],stage) for pool in self.pools]
        value=math.fsum(f.result() for f in futures)/3
        self.pairs[key]=value
        return value
    def evidence(self):
        return {"coverage":fingerprint(self.coverage),"sample":fingerprint(self.sample),
                "sampleCounts":{y:len(ids) for y,ids in self.sample.items()},
                "distanceCache":{"hits":self.hits,"misses":self.misses},
                "scorePreparationSeconds":round(self.prepareSeconds,3),
                "generationSeconds":round(perf_counter()-self.started-self.prepareSeconds,3)}
    def close(self):
        for pool in self.pools:pool.shutdown(wait=True,cancel_futures=True)
        self.pools=[]
    def __enter__(self):return self
    def __exit__(self,*args):self.close()
