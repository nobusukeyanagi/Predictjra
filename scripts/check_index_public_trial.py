"""Run real multi-group index trial output without deployment or adoption."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import continuous_lab as lab
import production_replay as projection
from promotion_gate import digest,runtime_manifest
from core.frozen_raw_days import reader
from index_shadow import prepare_live_scorer
from copy import deepcopy
import promotion_gate as gate

def main():
    plan=lab.load(lab.STORE/"rounds/165/plan.json")
    key,spec=next((k,s) for k,s in plan["specs"].items() if s.get("family")=="expanded" and s["config"].get("source")=="raw")
    source=projection.groups()
    # Use a single frozen revision for raw data, from the current checked-out
    # commit. This drill verifies output coverage, not historical equivalence
    # to R165 (which is tested separately on R165's frozen raw revision).
    commit=lab.head()
    event={"id":key,"eventId":"e"*16,"spec":spec,"codeDigest":digest(),"runtimeManifest":runtime_manifest()}
    manifest_before=projection.MANIFEST.read_bytes() if projection.MANIFEST.exists() else None
    with TemporaryDirectory(prefix="predictjra-index-public-") as tmp:
        out=Path(tmp)/"output"
        result=projection.prepare_index_trial(event,source,commit,out)
        for paths in source.values():
            for path in paths:
                original=projection.load(path)
                rebuilt=projection.load(out/path.relative_to(lab.ROOT))
                for a,b in zip(original["days"],rebuilt["days"],strict=True):
                    assert a["date"]==b["date"]
                    for r,q in zip(a["races"],b["races"],strict=True):
                        assert r["raceId"]==q["raceId"] and r.get("result")==q.get("result")
                        if not projection.excluded(r):
                            assert q["winMain"]==q["prediction"]["axes"][0]
        assert (projection.MANIFEST.read_bytes() if projection.MANIFEST.exists() else None)==manifest_before
        # Use the latest stored race day as a hypothetical pending target.
        # Compare prepared live inference and the actual application routine
        # with the independent full-period projection.
        all_days=sorted([d for paths in source.values() for path in paths for d in projection.load(path)["days"]],key=lambda d:d["date"])
        target=all_days[-1]["date"]
        prior={d["date"]:d["races"] for d in all_days if d["date"]<target and lab.complete_day(d)}
        scorer=prepare_live_scorer(spec,prior,target,reader(lab.ROOT,commit))
        expected={r["raceId"]:r["prediction"] for d in projection.load(out/"data/races.json")["days"] if d["date"]==target for r in d["races"] if not projection.excluded(r)}
        ctx=(event,gate.LEGACY,{"index":{key:scorer},"selection":None})
        count=0
        for source_race in all_days[-1]["races"]:
            if projection.excluded(source_race):continue
            race=deepcopy(source_race)
            race.pop("result",None);race["status"]="pending"
            (race.get("modelMeta") or {}).pop("labProduction",None)
            gate.apply_live(race,target,ctx)
            assert race["prediction"]==expected[race["raceId"]]
            count+=1
        assert count==len(expected) and count>0
        result["liveTrialDate"]=target;result["liveTrialRaces"]=count;result["liveReplayEqual"]=True
        print("INDEX PUBLIC TRIAL",json.dumps(result),flush=True)

if __name__=="__main__":
    main()
