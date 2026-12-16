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
if mid in {m["modelIdentity"] for m in plan["layout"]["models"]}:
    env["result"]["reviewInputs"]={str(y):[[coverage[str(y)][0],[1,2,3],[.4,.3,.3],[.4,.3,.3],[.4,.3,.3],1]] for y in RESEARCH_YEARS}
with TemporaryDirectory() as d:
    session=Session(d,plan)
    assert len(session.pending())==len(plan["tasks"])
    from core.renewal_envelope import write_envelope,read_envelope
    from unittest.mock import patch
    source=Path(d)/"incoming.gz"
    write_envelope(source,env)
    if hasattr(session,"accept_file"):
        original=source.read_bytes()
        with patch("core.renewal_session.write_envelope",side_effect=AssertionError("unnecessary recompression")):
            session.accept_file(source)
        assert session.path(mid).read_bytes()==original
        assert read_envelope(session.path(mid))==env
        source.write_bytes(b"invalid gzip")
        try:session.accept_file(source)
        except (OSError,EOFError,ValueError):pass
        else:raise AssertionError("corrupt artifact accepted")
        assert session.path(mid).read_bytes()==original
    else:session.accept(mid,env)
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

from core.renewal_pair_cache import PairCache
c=PairCache("snapshot");rules=[{"rule":i} for i in range(8)]
assert [c.value("a","b",r,lambda:.25) for r in rules]==[.25]*8
c=PairCache("snapshot",c.export());rules[-1]={"rule":9}
assert [c.value("b","a",r,lambda:.5) for r in rules]==[.25]*7+[.5] and c.hits==7
assert PairCache("changed",c.export()).value("a","b",rules[0],lambda:.75)==.75
