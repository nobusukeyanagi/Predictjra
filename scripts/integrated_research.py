"""Round-boundary integration of expanded index/raw candidates with legacy search."""
from collections import defaultdict
import gzip,json,subprocess
from pathlib import Path

def evolve_config(parent,seed):
    """Mutate a research-ranked model while retaining its useful settings."""
    import copy,random
    import raw_racing_research as raw
    rng=random.Random(seed+49109)
    donor=raw.configuration(seed)
    cfg=copy.deepcopy(donor)
    cfg.update(copy.deepcopy(parent))
    cfg["index"]={**donor["index"],**copy.deepcopy(parent.get("index",{}))}
    cfg.setdefault("source","raw")
    # Ensure an actual learning parameter changes; an unused index parameter
    # alone would be a nominally different but identical raw-only model.
    keys=("window","refit","leaves","iterations","regularization")
    choices={"window":(22000,40000,60000,90000),"refit":(8,12,16),
             "leaves":(8,12,18,24),"iterations":(55,75,100),"regularization":(7,12,20)}
    key=rng.choice(keys)
    cfg[key]=rng.choice([v for v in choices[key] if v!=cfg[key]])
    for key in ("featureMode","source","minWinRatio",*keys):
        if rng.random()<.18:cfg[key]=donor[key]
    for key in cfg["index"]:
        if rng.random()<.25:cfg["index"][key]=donor["index"][key]
    if all(cfg.get(k)==parent.get(k) for k in keys):
        key=rng.choice(keys);cfg[key]=rng.choice([v for v in choices[key] if v!=cfg[key]])
    return cfg

def add_candidates(plan,state,commit,load,parents=None,seen=None):
    import raw_racing_research as raw
    import continuous_lab as lab
    plan["rawCommit"]=commit
    plan["researchMode"]="integrated-v2"
    categories=plan.setdefault("categories",{})
    seen=set(seen or ())|set(plan["specs"])
    parents=parents or []
    n=state["round"]
    # Use a rotating elite parent, favouring the best research performers.
    # Bootstrap only if there are no completed expanded research results.
    parent=parents[((n-109)//2)%min(4,len(parents))]["spec"]["config"] if parents else raw.configuration(n*6)
    for category in ("index-evolve","index-explore"):
        for attempt in range(128):
            seed=n*1009+attempt*17
            cfg=evolve_config(parent,seed) if category=="index-evolve" else raw.configuration(seed+1)
            policies=[{**p,"minWinRatio":cfg["minWinRatio"]} for p in raw.policy_grid()]
            specs=[{"family":"expanded","config":cfg,"policy":p} for p in policies]
            candidates={lab.spec_id(spec):spec for spec in specs}
            if len(candidates)!=24 or set(candidates)&seen:continue
            plan["specs"].update(candidates)
            categories.update({k:category for k in candidates})
            seen.update(candidates)
            break
        else:raise RuntimeError("Unable to generate 24 distinct "+category+" theories")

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
