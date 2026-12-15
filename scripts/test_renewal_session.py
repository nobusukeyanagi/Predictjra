"""Checkpoint-resume tests on fictional model results, no real round."""
from pathlib import Path
from tempfile import TemporaryDirectory
from copy import deepcopy
import json
from core.renewal_session import Session,prepare_inputs
from core.renewal_round import make_plan
from core.renewal_layout import RESEARCH_YEARS
root=Path(__file__).resolve().parents[1]
initial=json.loads((root/"data/history_cache/continuous_lab/renewal_initial_parents.json").read_text())
args=prepare_inputs(201,initial)
years=(*RESEARCH_YEARS,2025)
plan=make_plan(204,source_commit="fixture",raw_commit="fixture",years=years,runtime={"fixture":True},**args)
mid=sorted(plan["tasks"])[0]
coverage={str(y):[str(y)+"-race"] for y in years}
records={t["id"]:{"id":t["id"],"snapshot":"fixture","coverage":coverage,
    "yearly":{str(y):{"n":1,"win":100,"tri":600,"winStake":100,"triStake":600} for y in years},
    "predictions":{str(y):[[1,2,3]] for y in years}} for t in plan["tasks"][mid]["theories"]}
env={"planIdentity":plan["identity"],"result":{"modelId":mid,"sourceCommit":"fixture","rawCommit":"fixture",
     "runtime":{"fixture":True},"coverage":coverage,"snapshot":"fixture","records":records}}
with TemporaryDirectory() as d:
    session=Session(d,plan)
    assert len(session.pending())==len(plan["tasks"])
    session.accept(mid,env)
    assert mid not in Session(d).pending()
    session.accept(mid,env)
    bad=deepcopy(env);bad["planIdentity"]="different"
    try:session.accept(mid,bad)
    except ValueError:pass
    else:raise AssertionError("stale checkpoint accepted")
    session.path(mid).write_bytes(b"broken")
    assert mid in session.pending()
    session.accept(mid,env)
    assert mid not in session.pending()
    try:session.finish({})
    except ValueError:pass
    else:raise AssertionError("incomplete session finalized")
print("PASS durable session checkpoint recovery, stale rejection, missing-model gate")
