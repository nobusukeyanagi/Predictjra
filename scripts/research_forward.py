"""Prospective, nonpublishing audit of a fixed research-only four-lineage cohort."""
from datetime import datetime, timezone, timedelta
from pathlib import Path
import hashlib
import json
import re
import subprocess

from core.json_io import read_json, write_json
from core.policy import RESEARCH_CATEGORIES, LIVE_HISTORY_START
from core.research_metrics import ranked_for_research, research_score, mean_roi
from core.frozen_inference import predict as frozen_predict
import continuous_lab as lab

ROOT=lab.ROOT
STORE=ROOT/"data/history_cache/research_forward"
JST=timezone(timedelta(hours=9))
MIN_DAYS=15
MIN_RACES=500

def now():
    return datetime.now(JST)

def choose(report):
    """Freeze one research-ranked leader per category. No check metrics."""
    if not report:return None
    if report.get("researchMode")=="renewal-report-v1":
        from core.renewal_layout import GROUPS
        categories=GROUPS
    elif report.get("generationDiagnostics",{}).get("policy") in ("generalization-v1","generalization-v2"):
        categories=RESEARCH_CATEGORIES
    else:return None
    ranked=ranked_for_research(report)
    selected=[]
    for category in categories:
        record=next((r for r in ranked if r.get("category")==category),None)
        if record is None or research_score(record) is None:
            return None
        selected.append({"id":record["id"],"category":category,"spec":record["spec"],
                         "researchScore":research_score(record)})
    return selected

def git_bytes(*args):
    return subprocess.check_output(["git",*args],cwd=ROOT)

def runtime_for(report):
    """Construct the exact trusted source manifest of the completed round."""
    manifest=report["researchManifest"]
    commit=manifest["codeCommit"];runtime=manifest["runtime"]
    if not re.fullmatch(r"[0-9a-f]{40}",commit):
        raise ValueError("Invalid research revision")
    files={}
    for entry in git_bytes("ls-tree","-r","-z",commit).split(b"\0"):
        if not entry:
            continue
        meta,name=entry.split(b"\t",1);name=name.decode()
        p=Path(name)
        if name!="requirements.txt" and not (p.suffix==".py" and
           (p.parts[0]=="scripts" or len(p.parts)==1) and not p.name.startswith("test_")):
            continue
        if meta.decode().split()[:2] not in (["100644","blob"],["100755","blob"]):
            raise ValueError("Nonregular research source: "+name)
        files[name]=hashlib.sha256(git_bytes("show",commit+":"+name)).hexdigest()
    fingerprint=hashlib.sha256(json.dumps(files,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    if fingerprint!=runtime["code"]:
        raise RuntimeError("Prospective source does not match frozen research")
    digest=hashlib.sha256()
    for name in ("continuous_lab.py","theory_lab.py","single_win_d3.py","single_win_d2.py","logic_lab.py",
                 "promotion_gate.py","core/policy.py","jra/baseline_v68.py"):
        digest.update(name.encode());digest.update(git_bytes("show",commit+":scripts/"+name))
    return {"version":2,"commit":commit,"files":files,"runtime":runtime,
            "python":runtime["python"],"packages":runtime["packages"]},digest.hexdigest()

def eligible_days(days, cohort, today):
    """Pre-race inputs only; never backfill an observation after the racing date."""
    return sorted([d for d in days if d["date"]>today and d["date"] not in cohort["dates"]
                   and d.get("races") and all(not r.get("result") for r in d["races"])
                   and any(not lab.excluded(r) and r.get("prediction") for r in d["races"])],
                  key=lambda d:d["date"])

def settle(cohort,days):
    by_date={d["date"]:d for d in days}
    changed=False
    for date,entry in cohort["dates"].items():
        if entry.get("settled"):
            continue
        day=by_date.get(date)
        if not day or not lab.complete_day(day):
            continue
        races={r["raceId"]:r for r in day["races"]}
        totals={k:lab.old.bucket() for k in ("baseline",*[c["id"] for c in cohort["candidates"]])}
        # Each method must be compared on exactly the same forecasted races.
        # No new race or newly computed selection can enter this evidence.
        for rid,item in entry["races"].items():
            race=races.get(rid)
            if not race or not race.get("result") or race.get("status") not in ("hit","miss"):
                continue
            lab.legacy.validate_result_payload(race["result"],rid)
            for key,pick in item["picks"].items():
                lab.old.add(totals[key],pick,race["result"])
        if totals["baseline"]["n"] and len({v["n"] for v in totals.values()})==1:
            entry["settled"]=totals
            changed=True
    return changed

def summary(cohort):
    keys=("baseline",*[c["id"] for c in cohort["candidates"]])
    total={k:lab.old.bucket() for k in keys}
    completed=[d["settled"] for d in cohort["dates"].values() if d.get("settled")]
    for row in completed:
        for key in keys:
            for field,value in row[key].items():
                total[key][field]+=value
    return {"dates":len(completed),"races":total["baseline"]["n"],
            "scores":{k:({**lab.old.ratios(v),"evaluation":mean_roi(lab.old.ratios(v))}
                         if v["n"] else None) for k,v in total.items()}}

def history_for(day,cohort,days,head):
    prior={d["date"]:d for d in lab.live_complete(days) if d["date"]<day}
    for year in cohort["years"]:
        if year<LIVE_HISTORY_START and year<=int(day[:4]):
            for d in lab.read_year(head,year):
                if d["date"]<day:
                    prior[d["date"]]=d
    return [prior[d] for d in sorted(prior)]

def forecast(cohort,day,days,head):
    date=day["date"]
    if date<=now().date().isoformat():
        return None
    # All eligible races must have complete canonical pre-race predictions.
    races=[r for r in day["races"] if not lab.excluded(r)]
    if not races or any(not r.get("prediction") or r.get("result") for r in races):
        return None
    ids={r["raceId"] for r in races}
    if len(ids)!=len(races):
        raise RuntimeError("Duplicate target race")
    historical=history_for(date,cohort,days,head)
    live=[d for d in lab.live_complete(days) if d["date"]<date]
    picks={r["raceId"]:{"picks":{"baseline":r["prediction"]}} for r in races}
    for candidate in cohort["candidates"]:
        event={**candidate,"runtimeManifest":cohort["runtimeManifest"],"codeDigest":cohort["codeDigest"]}
        spec=candidate["spec"]
        expanded=spec.get("family")=="expanded" or (spec.get("family")=="renewal" and spec["model"]["structure"]["family"]=="expanded")
        output=frozen_predict(ROOT,event,date,historical if expanded else live,races,raw_commit=head if expanded else None)
        if set(output)!=ids:
            raise RuntimeError("Prospective candidate race coverage mismatch")
        for rid,pick in output.items():
            picks[rid]["picks"][candidate["id"]]=pick
        if date<=now().date().isoformat():
            return None
    # Timestamp after every method has actually predicted; no partial observations.
    return {"observedAt":now().isoformat(),"inputCommit":head,"races":picks}

def main():
    days=lab.live_data()
    today=now().date().isoformat()
    current=read_json(STORE/"current.json",{})
    path=STORE/"cohorts"/(str(current.get("id"))+".json") if current.get("id") else None
    cohort=read_json(path) if path else None
    if cohort:
        if settle(cohort,days):
            cohort["summary"]=summary(cohort);write_json(path,cohort)
        info=summary(cohort)
        if info["dates"]>=MIN_DAYS and info["races"]>=MIN_RACES and all(d.get("settled") for d in cohort["dates"].values()):
            cohort["completedAt"]=cohort.get("completedAt") or now().isoformat()
            write_json(path,cohort)
            cohort=None
    if cohort is None:
        report=read_json(lab.STORE/"latest.json",{})
        candidates=choose(report)
        if not candidates or (path and report["round"]<=current.get("round",0)):
            print("No new generalized cohort yet");return
        # Avoid creating empty cohorts on days without prepared future races.
        if not eligible_days(days,{"dates":{}},today):
            print("No future prepared race date");return
        runtime,digest=runtime_for(report)
        cohort={"version":1,"round":report["round"],"createdAt":now().isoformat(),
                "years":sorted(set(report["developmentYears"]+report["checkYears"])),
                "candidates":candidates,"runtimeManifest":runtime,"codeDigest":digest,"dates":{}}
        path=STORE/"cohorts"/("R"+str(report["round"])+".json")
        if path.exists():
            raise RuntimeError("Cohort already exists")
        write_json(path,cohort)
        write_json(STORE/"current.json",{"id":path.stem,"round":report["round"]})
    # One prepared date per run keeps the independent job bounded.
    upcoming=eligible_days(days,cohort,today)
    if upcoming and not cohort.get("completedAt"):
        head=git_bytes("rev-parse","HEAD").decode().strip()
        entry=forecast(cohort,upcoming[0],days,head)
        if entry:
            cohort["dates"][upcoming[0]["date"]]=entry
            write_json(path,cohort)
    info=summary(cohort);cohort["summary"]=info;write_json(path,cohort)
    print("FORWARD RESEARCH",json.dumps({"round":cohort["round"],**info},ensure_ascii=False))
    import os
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"],"a",encoding="utf-8") as out:
            out.write("# 独立将来検証 R"+str(cohort["round"])+"\n\n")
            out.write(f"確定 {info['dates']}開催日 / {info['races']}レース。採用判定には使用しない。\n\n")
            out.write("|研究区分|評価|\n|---|---:|\n")
            for key,label in [("baseline","本番"),*((c["id"],c["category"]) for c in cohort["candidates"])]:
                score=info["scores"][key]
                out.write(f"|{label}|"+(f"{score['evaluation']:.2f}" if score else "未確定")+"|\n")

if __name__=="__main__":
    main()
