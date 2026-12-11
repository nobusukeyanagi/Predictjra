"""Read-only benchmark of one archived raw-only index model across its full period."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from time import perf_counter
import gzip
import json
import subprocess
import continuous_lab as lab
import raw_racing_research as raw
import raw_racing_data as facts
from core.research_runtime import identity
from core.index_score_cache import raw_snapshot_identity

def main():
    root=lab.ROOT
    directory=lab.STORE/"rounds/165"
    plan=lab.load(directory/"plan.json")
    report=lab.load(directory/"report.json")
    records=lab.load(directory/"expanded.json")["records"]
    first=next(s for s in plan["specs"].values() if s.get("family")=="expanded" and s["config"].get("source")=="raw")
    config=first["config"]
    chosen=[(k,s) for k,s in plan["specs"].items() if s.get("family")=="expanded" and s["config"]==config]
    years=sorted(map(int,records[chosen[0][0]]))
    days={d["date"]:d["races"] for year in years for d in lab.read_year(plan["sourceCommit"],year)}
    def raw_day(day):
        commit=plan["rawCommit"]
        rel=f"data/history_cache/raw_racing/days/{day[:4]}/{day}.json.gz"
        p=subprocess.run(["git","show",commit+":"+rel],cwd=root,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
        if p.returncode==0:return json.loads(gzip.decompress(p.stdout))
        if int(day[:4])<2022:
            rel=f"data/history_cache/research_extension/{day[:4]}/pairs/{day}.json"
            p=subprocess.run(["git","show",commit+":"+rel],cwd=root,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
            if p.returncode==0:return {rid:{"rows":facts.csv_rows(pair["result"]),"sources":[pair["source"]]} for rid,pair in json.loads(p.stdout).items()}
        return {}
    policies=[s["policy"] for _,s in chosen]
    with TemporaryDirectory() as tmp,patch.dict("os.environ",{"GITHUB_OUTPUT":""}):
        cache={"directory":Path(tmp),"rawIdentity":raw_snapshot_identity(root,plan["rawCommit"]),"runtime":identity(root)}
        t=perf_counter()
        cold=raw.evaluate_config(config,policies,days=days,read_day=raw_day,score_cache=cache)
        cold_time=perf_counter()-t
        for (k,_),result in zip(chosen,cold,strict=True):
            assert result["years"]==records[k],("Archived index totals changed",k)
        files=list(Path(tmp).glob("*.json.gz"))
        assert files,"Index score cache did not fit"
        with patch.object(raw,"walk_forward_index_scores",side_effect=AssertionError("Warm index run retrained")):
            t=perf_counter()
            warm=raw.evaluate_config(config,policies,days=days,read_day=raw_day,score_cache=cache)
            warm_time=perf_counter()-t
        assert warm==cold
        print("REAL INDEX BENCHMARK",json.dumps({"round":165,"years":years,"days":len(days),"theories":len(chosen),"races":sum(len(r) for r in days.values()),"coldSeconds":round(cold_time,2),"warmSeconds":round(warm_time,2),"speedup":round(cold_time/warm_time,2),"cacheBytes":sum(p.stat().st_size for p in files),"archivedAnnualEqual":True,"warmEqual":True}),flush=True)

if __name__=="__main__":
    main()
