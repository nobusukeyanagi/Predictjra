"""Run real multi-group index trial output without deployment or adoption."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import continuous_lab as lab
import production_replay as projection
from promotion_gate import digest,runtime_manifest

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
        print("INDEX PUBLIC TRIAL",json.dumps(result),flush=True)

if __name__=="__main__":
    main()
