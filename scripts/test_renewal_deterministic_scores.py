"""Verify repeatable expanded probabilities and inspect archived R212 evidence."""
from pathlib import Path
import numpy as np
from raw_racing_research import index_estimators,canonical_index_probabilities
from core.renewal_envelope import read_envelope
from core.renewal_layout import period_research_score,RESEARCH_YEARS
rng=np.random.default_rng(212)
x=rng.normal(size=(3000,9));y=(x[:,0]+x[:,1]*.2>0).astype(int)
cfg={"algorithm":"extra-trees","iterations":55,"leaves":12,"regularization":12}
model=index_estimators(cfg)[0]
model.fit(x,y)
first=canonical_index_probabilities(model,x[:200])
assert model.steps[-1][1].n_jobs==1
for _ in range(8):
    assert np.array_equal(first,canonical_index_probabilities(model,x[:200]))
other=index_estimators(cfg)[0];other.fit(x,y)
assert np.array_equal(first,canonical_index_probabilities(other,x[:200]))
assert np.all(np.isfinite(first)) and np.all((first>=0)&(first<=1))
root=Path(__file__).resolve().parents[1]
archive=root/"data/history_cache/continuous_lab/renewal_failed_attempts/212/e31dd052"
if archive.exists():
    p=read_envelope(archive/"plan.json.gz")
    assert p["round"]==212 and p["identity"]=="e31dd052b951dfd965820b05d88dcdb0caa300011bf31c8ad65ed6de15bba868"
    candidates=[]
    for m in p["layout"]["models"]:
        mid=m["modelIdentity"]
        env=read_envelope(archive/"workers"/(mid+".json.gz"))
        assert env["planIdentity"]==p["identity"]
        for t in m["theories"]:
            r=env["result"]["records"][t["id"]]
            candidates.append((period_research_score(r["yearly"],RESEARCH_YEARS),t["id"],mid))
    score,tid,mid=min(candidates,key=lambda c:(-c[0],c[1]))
    model=p["tasks"][mid]["model"]
    print("ARCHIVED R212 WINNER",score,tid,mid,model["spec"].get("config",{}).get("algorithm","histogram/default"),flush=True)
print("PASS deterministic expanded probability scoring")
