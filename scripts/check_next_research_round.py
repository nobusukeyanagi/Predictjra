"""Exercise the held next round in an isolated copy, never promote or publish."""
import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import continuous_lab as lab
import research_maintenance
from core.research_runtime import verify_plan

def main():
    root=lab.ROOT
    original=lab.STORE
    state=lab.state()
    assert research_maintenance.paused(state,root)
    assert not (lab.round_dir(state)/"plan.json").exists()
    before=lab.STATE.read_bytes()
    with TemporaryDirectory(prefix="predictjra-round-check-") as temp:
        temp=Path(temp)
        store=temp/"research"
        shutil.copytree(original,store)
        with patch.object(lab,"STORE",store),patch.object(lab,"STATE",store/"state.json"),patch("promotion_gate.tick",side_effect=AssertionError("Unexpected adoption during isolated check")):
            prepared=lab.prepare_round(state,lab.live_data())
            plan=lab.plan(prepared)
            verify_plan(plan,root)
            assert len(plan["categories"])==96 and all(list(plan["categories"].values()).count(k)==24 for k in lab.RESEARCH_CATEGORIES)
            lab.write(lab.STATE,prepared)
            assert lab.plan(lab.state())==plan
            first=prepared["years"][0]
            with patch("core.selection_score_cache.cache_directory",return_value=temp/"scores"),patch.dict("os.environ",{"GITHUB_OUTPUT":""}):
                lab.evaluate(prepared,plan,first)
            path=lab.round_dir(prepared)/f"{first}.json"
            year=lab.load(path)
            assert set(year["predictionFingerprints"])=={k for k,v in plan["specs"].items() if v.get("family")!="expanded"}|{"baseline"}
            assert all(f["races"]==year["totals"][k]["n"] for k,f in year["predictionFingerprints"].items())
            # Exercise the real run() resume routing, with the next computation
            # and adoption deliberately replaced by isolated assertions.
            with patch("research_maintenance.paused",return_value=False),patch("promotion_gate.tick"),patch.object(lab,"evaluate") as evaluate:
                lab.run()
                assert evaluate.call_count==1
                assert evaluate.call_args.args[2]==prepared["years"][1]
            assert path.exists() and lab.load(path)==year
            print("HELD ROUND CHECK",json.dumps({"round":state["round"],"theories":len(plan["categories"]),"years":prepared["years"],"actualYear":first,"raceCount":year["raceCount"],"resumeYear":prepared["years"][1],"productionUntouched":True}),flush=True)
    assert lab.STATE.read_bytes()==before and not (lab.round_dir(state)/"plan.json").exists()

if __name__=="__main__":
    main()
