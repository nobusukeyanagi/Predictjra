"""Isolated research tasks. Only the coordinator persists canonical state."""
import argparse
import json
import os
import re
import shutil
from pathlib import Path
from collections import defaultdict
import continuous_lab as lab
from core.json_io import atomic_write_bytes
from core.research_generation import generalization_enabled

CACHE_DIRS={"scores":".ci-research-scores","indexes":".ci-index-scores"}

def output(key,value):
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"],"a",encoding="utf-8") as f:
            f.write(f"{key}={value}\n")

def expanded_specs(p):
    return {k:v for k,v in p["specs"].items()
            if v.get("family")=="expanded" and k not in p.get("controlEvents",{})}

def expanded_identity(p):
    return lab.sha([p["sourceCommit"],p["rawCommit"],expanded_specs(p)])

def model_groups(p):
    groups=defaultdict(list)
    for k,s in expanded_specs(p).items():
        groups["model-"+lab.sha(s["config"])].append(k)
    return dict(groups)

def annual_keys(p):
    return {"baseline",*(k for k,v in p["specs"].items()
        if v.get("family")!="expanded" and k not in p.get("controlEvents",{}))}

def plan_identity(s,p):
    return lab.sha([s["round"],s["sourceCommit"],s["years"],p])

def pending(s,p,directory):
    saved=lab.load(directory/"expanded.json",{}) or {}
    if model_groups(p) and saved.get("identity")!=expanded_identity(p):
        saved={}
    evidence=saved.get("predictionFingerprints",{})
    records=saved.get("records",{})
    capture=p.get("researchManifest",{}).get("version",1)>=2
    models=[task for task,keys in model_groups(p).items()
            if not all(k in records and (not capture or k in evidence) for k in keys)]
    years=[f"year-{y}" for y in s["years"] if not (directory/f"{y}.json").exists()]
    return models+years

def current():
    s=lab.state()
    directory=lab.round_dir(s)
    p=lab.load(directory/"plan.json")
    if not p or p["round"]!=s["round"] or p["sourceCommit"]!=s["sourceCommit"]:
        raise RuntimeError("No matching immutable research plan")
    lab.verify_frozen_plan(p,lab.ROOT)
    return s,p,directory

def finish(s,p,directory):
    if pending(s,p,directory):return False
    lab.summarize(s,p)
    from promotion_gate import tick
    tick(lab.live_data())
    return True

def prepare():
    s=lab.state()
    from research_maintenance import paused
    if paused(s,lab.ROOT):
        output("parallel","false")
        return
    if s["round"]>=201:
        raise RuntimeError("Renewal cutover not yet enabled; legacy coordinator must not start R201")
    days=lab.live_data()
    s=lab.prepare_round(s,days)
    existing=lab.load(lab.round_dir(s)/"plan.json")
    if existing:lab.verify_frozen_plan(existing,lab.ROOT)
    lab.write(lab.STATE,s)
    from promotion_gate import tick
    tick(days)
    p=lab.plan(s)
    lab.verify_frozen_plan(p,lab.ROOT)
    directory=lab.round_dir(s)
    tasks=pending(s,p,directory)
    if not tasks:
        finish(s,p,directory)
        output("parallel","false")
        return
    output("matrix",json.dumps({"include":[{"task":t} for t in tasks]},separators=(",",":")))
    output("parallel","true")
    print("PARALLEL PLAN",s["round"],tasks,flush=True)

def cache_snapshot():
    return {name:{p.name:p.stat().st_mtime_ns for p in (lab.ROOT/path).glob("*.json.gz")}
            for name,path in CACHE_DIRS.items()}

def export_cache(before,dest):
    for name,path in CACHE_DIRS.items():
        for p in (lab.ROOT/path).glob("*.json.gz"):
            if before[name].get(p.name)==p.stat().st_mtime_ns:continue
            target=dest/name/p.name
            target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(p,target)

def worker(task,dest):
    s,p,directory=current()
    if task not in pending(s,p,directory):
        raise ValueError("Task not pending in its immutable plan")
    before=cache_snapshot()
    if task.startswith("year-"):
        year=int(task[5:])
        if year not in s["years"]:raise ValueError("Unknown year")
        lab.evaluate(s,p,year)
        result=lab.load(directory/f"{year}.json")
    else:
        keys=model_groups(p)[task]
        from integrated_research import advance_expanded
        advance_expanded(s,p,lab.read_year,lab.ROOT,directory,max_groups=1,group_key=task[6:])
        saved=lab.load(directory/"expanded.json")
        result={"identity":saved["identity"]}
        for field in ("records","predictionFingerprints","predictionSamples"):
            if field in saved:result[field]={k:saved[field][k] for k in keys if k in saved[field]}
    dest.mkdir(parents=True,exist_ok=True)
    lab.write(dest/"result.json",{"task":task,"plan":plan_identity(s,p),"result":result})
    export_cache(before,dest)

def merge_result(s,p,directory,envelope):
    task=envelope["task"]
    result=envelope["result"]
    if envelope["plan"]!=plan_identity(s,p):
        raise ValueError("Worker used a different plan or snapshot")
    if task.startswith("year-"):
        year=int(task[5:])
        if task!=f"year-{year}" or year not in s["years"]:raise ValueError("Unexpected year")
        if (result["year"]!=year or result["version"]!=lab.VERSION or
            result["sourceCommit"]!=s["sourceCommit"] or set(result["totals"])!=annual_keys(p) or
            set(result["predictionFingerprints"])!=annual_keys(p)):
            raise ValueError("Annual result does not match its plan")
        if any(result["predictionFingerprints"][k]["races"]!=v["n"] for k,v in result["totals"].items()):
            raise ValueError("Incomplete annual evidence")
        path=directory/f"{year}.json"
        old=lab.load(path)
        if old is not None and old!=result:raise ValueError("Conflicting annual result")
        lab.write(path,result)
    else:
        keys=set(model_groups(p)[task])
        if result["identity"]!=expanded_identity(p) or set(result["records"])!=keys:
            raise ValueError("Expanded result does not match its model")
        years=set(map(str,s["years"]))
        capture=p.get("researchManifest",{}).get("version",1)>=2
        if capture and set(result.get("predictionFingerprints",{}))!=keys:
            raise ValueError("Missing expanded evidence")
        if generalization_enabled(p.get("generationPolicy")):
            if set(result.get("predictionSamples",{}))!=keys:
                raise ValueError("Missing expanded samples")
        for k,records in result["records"].items():
            if set(records)!=years:raise ValueError("Missing expanded years")
            if capture:
                fingerprints=result["predictionFingerprints"][k]
                if set(fingerprints)!=years or any(fingerprints[y]["races"]!=v["raw_probability"]["n"] for y,v in records.items()):
                    raise ValueError("Incomplete expanded evidence")
        path=directory/"expanded.json"
        saved=lab.load(path,{}) or {}
        if saved.get("identity")!=result["identity"]:
            saved={"identity":result["identity"],"records":{}}
        for field in ("records","predictionFingerprints","predictionSamples"):
            incoming=result.get(field,{})
            if not incoming:continue
            store=saved.setdefault(field,{})
            for k,v in incoming.items():
                if k not in keys or (k in store and store[k]!=v):
                    raise ValueError("Conflicting expanded result")
                store[k]=v
        lab.write(path,saved)

def import_cache(folder):
    for name,path in CACHE_DIRS.items():
        dest=lab.ROOT/path
        for p in (folder/name).glob("*.json.gz"):
            if not re.fullmatch(r"[a-f0-9]{64}\.json\.gz",p.name) or p.stat().st_size>64*1024*1024:
                continue
            if not (dest/p.name).exists():
                atomic_write_bytes(dest/p.name,p.read_bytes())
    for path in CACHE_DIRS.values():
        files=sorted((lab.ROOT/path).glob("*.json.gz"),key=lambda p:p.stat().st_mtime_ns,reverse=True)
        for f in files[8:]:f.unlink(missing_ok=True)

def merge(folder):
    s,p,directory=current()
    seen=set()
    errors=[]
    for file in sorted(folder.glob("research-task-*/result.json")):
        try:
            envelope=json.loads(file.read_text())
            task=envelope["task"]
            if task in seen or file.parent.name!="research-task-"+task:
                raise ValueError("Duplicate or mismatched task artifact")
            merge_result(s,p,directory,envelope)
            seen.add(task)
            import_cache(file.parent)
        except Exception as exc:
            errors.append(str(exc))
            print("::warning::Rejected research artifact:",file,exc,flush=True)
    if errors or pending(s,p,directory):
        print("PARALLEL RETRY",s["round"],pending(s,p,directory),errors,flush=True)
        output("complete","false")
        return
    finish(s,p,directory)
    output("complete","true")

def main():
    parser=argparse.ArgumentParser()
    group=parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--parallel-prepare",action="store_true")
    group.add_argument("--parallel-worker",nargs=2,metavar=("TASK","DIRECTORY"))
    group.add_argument("--parallel-merge",type=Path)
    args=parser.parse_args()
    if args.parallel_prepare:prepare()
    elif args.parallel_worker:worker(args.parallel_worker[0],Path(args.parallel_worker[1]).resolve())
    else:merge(args.parallel_merge.resolve())

if __name__=="__main__":main()
