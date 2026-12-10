from integrated_research import add_candidates,evolve_config
from raw_racing_research import configuration
from unittest.mock import patch
import continuous_lab as lab
plan={"specs":{},"sourceCommit":"frozen"}
parent=configuration(109)
parents=[{"spec":{"family":"expanded","config":parent},"score":90}]
add_candidates(plan,{"round":109},"raw-frozen",lambda *args:{},parents=parents)
assert plan["rawCommit"]=="raw-frozen" and plan["researchMode"]=="integrated-v2"
assert len(plan["specs"])==48
assert list(plan["categories"].values()).count("index-evolve")==24
assert list(plan["categories"].values()).count("index-explore")==24
evolved=[s["config"] for k,s in plan["specs"].items() if plan["categories"][k]=="index-evolve"]
assert all(c==evolved[0] for c in evolved)
assert any(evolved[0][k]!=parent[k] for k in ("window","refit","leaves","iterations","regularization"))
assert evolve_config(parent,42)==evolve_config(parent,42)
second={"specs":{}}
add_candidates(second,{"round":109},"raw-frozen",lambda *args:{},parents=parents,seen=plan["specs"])
assert not set(second["specs"])&set(plan["specs"])
print("PASS separate index evolution and exploration, 24 each, deterministic distinct plans")
