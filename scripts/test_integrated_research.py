from integrated_research import add_candidates,evolve_config,advance_expanded
from raw_racing_research import configuration
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path
import continuous_lab as lab
plan={"specs":{},"sourceCommit":"frozen"}
parent=configuration(109)
entry={"spec":{"family":"expanded","config":parent,"policy":{"edge":0.,"place":0.,"delta":0}},"score":90}
parents={"index-evolve":[entry],"index-explore":[entry]}
add_candidates(plan,{"round":109},"raw-frozen",lambda *args:{},parents=parents)
assert plan["rawCommit"]=="raw-frozen" and plan["researchMode"]=="integrated-v3"
assert len(plan["specs"])==48
for category in ("index-evolve","index-explore"):
    keys=[k for k in plan["specs"] if plan["categories"][k]==category]
    assert len(keys)==24
    assert len({lab.sha(plan["specs"][k]["config"]) for k in keys})==3
evolved=[s["config"] for k,s in plan["specs"].items() if plan["categories"][k]=="index-evolve"]
assert all(any(c[k]!=parent[k] for k in ("window","refit","leaves","iterations","regularization")) for c in evolved)
assert list(plan["origins"].values()).count("fresh")==8
assert evolve_config(parent,42)==evolve_config(parent,42)
second={"specs":{}}
add_candidates(second,{"round":110},"raw-frozen",lambda *args:{},parents=parents,seen=plan["specs"])
assert not set(second["specs"])&set(plan["specs"])
assert list(second["origins"].values()).count("fresh")==16
with TemporaryDirectory() as tmp:
    path=Path(tmp)
    def fake(cfg,policies,**kwargs):return [{"years":{"2022":{"ok":True}}} for _ in policies]
    with patch("raw_racing_research.evaluate_config",side_effect=fake) as mock:
        for n in range(6):
            assert advance_expanded({"years":[2022]},plan,lambda *a:[],path,path,max_groups=1)==(n==5)
            assert len(lab.load(path/"expanded.json")["records"])==8*(n+1)
        assert advance_expanded({"years":[2022]},plan,lambda *a:[],path,path,max_groups=1)
        assert mock.call_count==6
print("PASS four-lineage index design, alternating fresh quota and per-model durable checkpoint")
