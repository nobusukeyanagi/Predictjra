"""Public numbering is independent of immutable plans and evaluation totals."""
import json
import re
import sys
from pathlib import Path
from build_lab_dashboard import public_round, public_theory_label, theory_numbers, round_number, STORE, current_parent_evidence, match_parent_record

assert public_round(108) is None
assert public_round(109)==1 and public_round(110)==2 and public_round(179)==71
assert public_round(None) is None
assert public_theory_label("R0")=="R0"
assert public_theory_label("R109-85")=="R1-85"
assert public_theory_label("R179-96")=="R71-96"
assert theory_numbers(109,{"specs":{"a":{},"b":{}}})=={"a":"R1-01","b":"R1-02"}
assert round_number({"round":179})==179
parent={"id":"a","parentRole":"score","score":90.0,"snapshot":"s"}
fixture={"round":205,"parentEvidence":{"a":{"parentRole":"score","score":90.0,"snapshot":"s"}}}
groups=current_parent_evidence(fixture,205,{"pools":{"selection-evolve":[parent]}})
assert groups["selection-evolve"]==[{"id":"a","parentRole":"score","researchScore":90.0,"snapshot":"s"}]
assert all(not v for v in current_parent_evidence(fixture,206,{"pools":{"selection-evolve":[parent]}}).values())
assert match_parent_record(groups["selection-evolve"][0],{"score":90.0},"s")
assert not match_parent_record(groups["selection-evolve"][0],{"score":90.0},"wrong")
assert not match_parent_record(groups["selection-evolve"][0],{"score":91.0},"s")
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
        for key in ("researchBest","validationBest","overallBest"):
            best=comparison.get(key)
            if best:
                assert best["round"] in {h["round"] for h in history}
                assert re.fullmatch(r"R"+str(best["round"])+r"-\d+",best["champion"]["theoryNumber"])
    pools=data["parentPools"]
    assert set(pools)=={"selection-evolve","selection-explore","index-evolve","index-explore"}
    for entries in pools.values():
        assert len(entries)<=8
        assert all(sum(e["parentRole"]==role for e in entries)<=limit for role,limit in (("score",4),("temporal",2),("diversity",2)))
        assert all(e["theoryNumber"] and isinstance(e["researchScore"],(int,float)) and (e["checkScore"] is None or isinstance(e["checkScore"],(int,float))) for e in entries)
    assert "research" not in data["rawRacing"]
print("PASS public round numbering, history scope and exact candidate counts")
