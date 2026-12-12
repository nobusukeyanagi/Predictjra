"""Public numbering is independent of immutable plans and evaluation totals."""
import json
import re
import sys
from pathlib import Path
from build_lab_dashboard import public_round, public_theory_label, theory_numbers, round_number, STORE, parent_roles, parent_pool_summary

assert public_round(108) is None
assert public_round(109)==1 and public_round(110)==2 and public_round(179)==71
assert public_round(None) is None
assert public_theory_label("R0")=="R0"
assert public_theory_label("R109-85")=="R1-85"
assert public_theory_label("R179-96")=="R71-96"
assert theory_numbers(109,{"specs":{"a":{},"b":{}}})=={"a":"R1-01","b":"R1-02"}
assert round_number({"round":179})==179
fixture={"round":205,"parentEvidence":{"a":{"parentRole":"score"},"b":{"parentRole":"temporal"},"c":{"parentRole":"diversity"},"d":{"parentRole":"unknown"}}}
assert parent_roles(fixture,204)=={"a":"score","b":"temporal","c":"diversity"}
assert parent_roles(fixture,203)=={} and parent_roles({},204)=={}
saved={"pools":{"selection-evolve":[{"id":"a","parentRole":"score"}],"index-explore":[{"id":"c","parentRole":"diversity"}]}}
summary=parent_pool_summary(fixture,204,{"a":"R1-01","b":"R2-02","c":"R3-03"},{"b":"index-evolve"},saved)
assert summary["selection-evolve"]==[{"id":"a","theoryNumber":"R1-01","parentRole":"score"}]
assert summary["index-evolve"][0]["id"]=="b" and summary["index-explore"][0]["id"]=="c"
assert summary["selection-explore"]==[]
assert all(not v for v in parent_pool_summary(fixture,203,{}, {},saved).values())

if len(sys.argv)>1:
    data=json.loads(Path(sys.argv[1]).read_text())
    state=json.loads((STORE/"state.json").read_text())
    assert data["round"]==public_round(round_number(state))
    history=data["history"]
    assert all(h["round"]>=1 for h in history)
    assert [h["round"] for h in history]==sorted({h["round"] for h in history})
    if history:
        assert history[0]["round"]==1
    assert data["completedRounds"]==len(history)
    assert data["candidateEvaluations"]==sum(h["candidateCount"] for h in history)
    for item in history:
        assert re.fullmatch(r"R"+str(item["round"])+r"-\d+",item["champion"]["theoryNumber"])
    for item in data["rounds"]:
        assert item["round"]==data["round"]
    comparison=data["comparison"]
    if comparison and history:
        assert comparison["label"]=="ラウンド"+str(history[-1]["round"])
        assert all(re.fullmatch(r"R"+str(history[-1]["round"])+r"-\d+",c["theoryNumber"]) for c in comparison["candidates"])
        last=history[-1]["round"]+108
        path=STORE/"rounds"/str(last+1)/"plan.json"
        roles=parent_roles(json.loads(path.read_text()) if path.exists() else {},last)
        assert all(c.get("parentRole")==roles.get(c["id"]) for c in comparison["candidates"])
        pools=comparison["parentPools"]
        assert set(pools)=={"selection-evolve","selection-explore","index-evolve","index-explore"}
        assert all(len(v)<=8 for v in pools.values())
        assert len({e["id"] for v in pools.values() for e in v})==sum(len(v) for v in pools.values())
        assert all(roles.get(e["id"])==e["parentRole"] for v in pools.values() for e in v)
        assert all(re.fullmatch(r"R\d+-\d+",e["theoryNumber"]) or e["theoryNumber"]=="旧研究理論" for v in pools.values() for e in v)
        for key in ("researchBest","validationBest","overallBest"):
            best=comparison.get(key)
            if best:
                assert best["round"] in {h["round"] for h in history}
                assert re.fullmatch(r"R"+str(best["round"])+r"-\d+",best["champion"]["theoryNumber"])
    assert "research" not in data["rawRacing"]
print("PASS public round numbering, history scope and exact candidate counts")
