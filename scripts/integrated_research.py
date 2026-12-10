"""Round-boundary integration of expanded index/raw candidates with legacy search."""
from collections import defaultdict
import gzip,json,subprocess
from pathlib import Path

def add_candidates(plan,state,commit,load):
    import raw_racing_research as raw
    import continuous_lab as lab
    # Freeze raw facts independently of the historical prediction snapshot.
    plan["rawCommit"]=commit
    plan["researchMode"]="integrated-v1"
    configs=[]
    n=state["round"]
    # First round deliberately includes recalculated and full fusion.
    for offset in (0,1):
        cfg=raw.configuration(n*6+offset+(n-109)%6)
        configs.append((cfg,[{**p,"minWinRatio":cfg["minWinRatio"]} for p in raw.policy_grid()]))
    prior=load(lab.ROOT/"data/history_cache/raw_racing/research.json",{}) or {}
    best=prior.get("champion")
    if best:configs.append((best["config"],[best["policy"]]))
    reports=lab.prior_reports(state)
    if reports:
        previous=(lab.best_for_research(load(lab.ROOT/reports[-1],{}) or {}) or {}).get("spec",{})
        if previous.get("family")=="expanded":
            configs.append((previous["config"],[previous["policy"]]))
    for cfg,policies in configs:
        for policy in policies:
            spec={"family":"expanded","config":cfg,"policy":policy}
            plan["specs"][lab.spec_id(spec)]=spec

def merge_results(state,plan,reports,read_year,old,root,directory):
    import raw_racing_research as raw
    from continuous_lab import sha,load,write
    specs={k:v for k,v in plan["specs"].items() if v.get("family")=="expanded"}
    path=directory/"expanded.json"
    saved=load(path,{})
    identity=sha([plan["sourceCommit"],plan["rawCommit"],specs])
    if saved.get("identity")!=identity:
        days={d["date"]:d["races"] for y in state["years"] for d in read_year(plan["sourceCommit"],y)}
        def raw_day(day):
            rel=f"data/history_cache/raw_racing/days/{day[:4]}/{day}.json.gz"
            p=subprocess.run(["git","show",plan["rawCommit"]+":"+rel],cwd=root,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
            return json.loads(gzip.decompress(p.stdout)) if p.returncode==0 else {}
        groups=defaultdict(list)
        for k,s in specs.items():
            groups[json.dumps(s["config"],sort_keys=True)].append((k,s))
        records={}
        for config,items in groups.items():
            result=raw.evaluate_config(json.loads(config),[s["policy"] for _,s in items],days=days,read_day=raw_day)
            for (k,_),r in zip(items,result):records[k]=r["years"]
        saved={"identity":identity,"records":records}
        write(path,saved)
    for k,years in saved["records"].items():
        for y in state["years"]:
            source=years[str(y)]
            base=reports[y]["totals"]["baseline"]
            # Reject mismatched race coverage or baseline, rather than mixing scores.
            assert all(source["baseline"][key]==value for key,value in base.items()),(k,y,"baseline mismatch")
            reports[y]["totals"][k]={key:source["raw_probability"][key] for key in base}
