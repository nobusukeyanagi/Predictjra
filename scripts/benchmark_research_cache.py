"""Read-only real-data comparison with archived round 165, using temporary paths."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from time import perf_counter
import argparse
import json
import continuous_lab as lab
from core.research_runtime import identity
from core.selection_score_cache import cache_directory

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--year",type=int,default=2022)
    args=parser.parse_args()
    root=lab.ROOT
    plan=lab.load(lab.STORE/"rounds/165/plan.json")
    archived=lab.load(lab.STORE/"rounds/165"/f"{args.year}.json")
    days=lab.read_year(plan["sourceCommit"],args.year)
    runtime=identity(root)
    plan={**plan,"researchManifest":{"runtime":runtime}}
    s={"round":165,"sourceCommit":plan["sourceCommit"]}
    with TemporaryDirectory() as tmp:
        temporary=Path(tmp)
        with patch.object(lab,"ROOT",temporary),patch.object(lab,"STORE",temporary/"research"),patch.object(lab,"read_year",return_value=days),patch.dict("os.environ",{"GITHUB_OUTPUT":""}):
            start=perf_counter()
            lab.evaluate(s,plan,args.year)
            cold=perf_counter()-start
            result=lab.load(lab.round_dir(s)/f"{args.year}.json")
            for field in ("totals","monthly","raceCount"):
                if result[field]!=archived[field]:
                    raise AssertionError("Archived round 165 differs: "+field)
            cache_files=list(cache_directory(temporary).glob("*.json.gz"))
            if not cache_files:
                raise AssertionError("Real annual cache did not fit or could not be written")
            size=sum(p.stat().st_size for p in cache_files)
            warm_state={**s,"round":166}
            with patch.object(lab,"walk_forward_scores",side_effect=AssertionError("Warm run retrained")):
                start=perf_counter()
                lab.evaluate(warm_state,plan,args.year)
                warm=perf_counter()-start
            assert lab.load(lab.round_dir(warm_state)/f"{args.year}.json")==result
    print("REAL RESEARCH BENCHMARK",json.dumps({"year":args.year,"round":165,"races":result["raceCount"],"theories":len(result["totals"])-1,"coldSeconds":round(cold,2),"warmSeconds":round(warm,2),"speedup":round(cold/warm,2),"cacheBytes":size,"archivedTotalsAndMonthlyEqual":True,"warmFingerprintsEqual":True}),flush=True)

if __name__=="__main__":
    main()
