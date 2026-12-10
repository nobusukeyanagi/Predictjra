#!/usr/bin/env python3
"""Build a compact public dashboard from committed research checkpoints.

Standard library only. No raw race features or shadow picks are copied.
The dashboard never edits the research or production data.
"""
from pathlib import Path
from datetime import datetime, timezone
import argparse, json, subprocess

ROOT=Path(__file__).resolve().parents[1]
STORE=ROOT/"data/history_cache/continuous_lab"
INITIAL=ROOT/"data/history_cache/logic_lab/report.json"
LEGACY_ROUNDS=8

def round_number(record):
    return (int(record['epoch'])-1)*LEGACY_ROUNDS+int(record['round'])+1 if 'epoch' in record else int(record['round'])

def report_path(record):
    if record.get('legacyPath'):return STORE/record['legacyPath']
    if 'epoch' in record:return STORE/'epochs'/str(record['epoch'])/str(record['round'])
    return STORE/'rounds'/str(record['round'])

def load(p,default=None):
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else default

def ratio(n,d): return 100*n/d if d else None

def totals(t):
    if not t:return None
    return {"races":t.get("n",0),"winROI":ratio(t.get("win",0),t.get("winStake",0)),
            "triROI":ratio(t.get("tri",0),t.get("triStake",0)),
            "winCappedROI":ratio(t.get("winCapped",0),t.get("winStake",0)),
            "triCappedROI":ratio(t.get("triCapped",0),t.get("triStake",0)),
            "winStake":t.get("winStake",0),"triStake":t.get("triStake",0),
            "winHits":t.get("winHits",0),"triHits":t.get("triHits",0)}

def compact(c,number=None):
    if not c:return None
    return {"id":c["id"],"theoryNumber":number,"spec":c.get("spec",{}),"score":c.get("score"),
            "gate":c.get("gate"),"development":totals(c.get("development")),
            "check":totals(c.get("check")),
            "yearly":{str(y):totals(t) for y,t in c.get("yearly",{}).items()}}

def baselines(report,round_path=None):
    if not report:return {}
    if round_path:
        return {str(y):totals(load(round_path/f"{y}.json",{}).get("totals",{}).get("baseline"))
                for y in report.get("developmentYears",[])+report.get("checkYears",[])}
    return {str(y):totals(t) for y,t in report.get("baseline",{}).get("yearly",{}).items()}

def theory_numbers(number,plan):
    # JSON preserves the immutable plan's insertion order (generation order).
    # Rank order must never be used to assign a number.
    return {key:f"R{number}-{i:02d}" for i,key in enumerate(plan.get("specs",{}),1)}

def build():
    s=load(STORE/"state.json",{})
    initial=load(INITIAL,{})
    current=round_number(s) if s else 1;years=s.get("years",[])
    rounds=[];history=[];verified_candidates=0;year_checks=0
    paths=[((int(p.parent.name)-1)*LEGACY_ROUNDS+int(p.name)+1,p)
           for p in (STORE/"epochs").glob("*/*") if p.is_dir() and p.name.isdigit() and p.parent.name.isdigit()]
    paths.extend((int(p.name),p) for p in (STORE/"rounds").glob("*") if p.is_dir() and p.name.isdigit())
    by_round={};first_numbers={};last_numbers={};champion_numbers={}
    for number,rp in sorted(paths):
        plan=load(rp/"plan.json",{})
        if not plan:continue
        numbers=theory_numbers(number,plan)
        by_round[number]=numbers
        for key,label in numbers.items():first_numbers.setdefault(key,label)
        report=load(rp/"report.json")
        ys=[]
        for y in sorted(rp.glob("[0-9][0-9][0-9][0-9].json")):
            data=load(y,{})
            if data.get("sourceCommit")==plan.get("sourceCommit") and data.get("version")==plan.get("version"):
                ys.append({"year":int(y.stem),"races":data.get("raceCount"),"predicted":data.get("totals",{}).get("baseline",{}).get("n")})
        count=len(plan.get("specs",{}))
        year_checks+=len(ys)*count
        if report:
            verified_candidates+=report.get("candidateCount",0)
            last_numbers.update(numbers)
            c=report.get("champion")
            label=last_numbers.get(c["id"]) if c else None
            champion_numbers[number]=label
            history.append({"round":number,"candidateCount":report.get("candidateCount"),
                            "champion":compact(c,label),"sourceCommit":report.get("sourceCommit")})
        if number==current:
            rounds.append({"round":number,"candidateCount":count,"years":ys,"complete":bool(report),
                           "sourceCommit":plan.get("sourceCommit")})
    completed=len(history)
    latest=load(STORE/"latest.json")
    rp=report_path(latest) if latest else None
    report=latest or initial
    if latest:
        n=round_number(latest)
        champion=compact(latest.get("champion"),champion_numbers.get(n));baseline=baselines(latest,rp)
        candidates=[compact(x,by_round.get(n,{}).get(x["id"])) for x in latest.get("ranked",[])]
        comparison={"label":f"ラウンド{round_number(latest)}","champion":champion,
                    "baseline":baseline,"candidates":candidates,"gate":champion.get("gate") if champion else None}
    elif initial:
        champion=compact(initial.get("finalist"))
        comparison={"label":"初回72候補比較（継続研究前）","champion":champion,"baseline":baselines(initial),
                    "candidates":[compact(c) for c in initial.get("ranked",[])],"gate":initial.get("retrospectiveGatePassed")}
    else:comparison=None
    try:
        updated=subprocess.check_output(["git","log","-1","--format=%cI","--","data/history_cache/continuous_lab","data/history_cache/logic_lab"],cwd=ROOT,text=True).strip() or None
    except subprocess.SubprocessError:updated=None
    shadow=load(STORE/"shadow"/"summary.json")
    trial=load(STORE/"shadow"/"trial.json")
    shadow_public=None
    if trial:
        shadow_public={"id":trial["id"],"startedAt":trial.get("startedAt"),"dates":(shadow or {}).get("dates",0),
                       "races":(shadow or {}).get("races",0),"baseline":totals((shadow or {}).get("baseline")),
                       "candidate":totals((shadow or {}).get("candidate")),
                       "enoughForReview":(shadow or {}).get("enoughForReview",False)}
    gate_root=STORE/"promotion"
    gate=load(gate_root/"summary.json")
    prod=load(gate_root/"production.json",{"events":[]})
    if gate:
        shadow_public={"id":gate["id"],"dates":gate["dates"],"races":gate["races"],
                       "baseline":totals(gate.get("baseline")),"candidate":totals(gate.get("candidate")),
                       "enoughForReview":gate["dates"]>=30 and gate["races"]>=1000,
                       "status":gate["status"],"historical":gate["historical"],"looks":gate["looks"],
                       "intervals":gate.get("intervals",{})}
    if shadow_public:
        trial_id=(gate or {}).get("trialId")
        frozen=load(gate_root/"trials"/trial_id/"trial.json",{}) if trial_id else {}
        n=round_number(frozen) if frozen.get("round") is not None else None
        shadow_public["theoryNumber"]=by_round.get(n,{}).get(shadow_public["id"]) or first_numbers.get(shadow_public["id"])
        # Use the immutable report from which this trial was selected, never
        # the latest champion or a later evaluation of the same theory.
        frozen_path=next((p for number,p in paths if number==n),None)
        frozen_report=load(frozen_path/"report.json",{}) if frozen_path else {}
        candidate=frozen_report.get("champion") or {}
        if candidate.get("id")!=shadow_public["id"]:
            candidate=next((c for c in frozen_report.get("ranked",[]) if c.get("id")==shadow_public["id"]),{})
        if (candidate.get("id")==shadow_public["id"] and
                frozen_report.get("sourceCommit")==frozen.get("sourceCommit")):
            shadow_public["historicalScore"]=candidate.get("score")
            shadow_public["historicalResults"]={
                period:{"candidate":totals(candidate.get(period)),
                        "baseline":totals(frozen_report.get("baseline",{}).get(period))}
                for period in ("development","check")
            }
    for event in prod["events"]:
        event["theoryNumber"]=first_numbers.get(event["id"])
    current_round=next((x for x in rounds if x["round"]==current),None)
    tasks=len(current_round["years"]) if current_round else 0
    return {"version":1,"publishedAt":datetime.now(timezone.utc).isoformat(),"checkpointAt":updated,
            "round":current,"completedRounds":completed,
            "years":years,"completedTasks":tasks,"totalTasks":len(years)+1,
            "periods":{"researchYears":[2022,2023,2024],
                       "validationYears":[y for y in years if y>=2025],
                       "validationStartYear":2025,"researchFixed":True},
            "rounds":rounds,"candidateEvaluations":verified_candidates+initial.get("candidateCount",0),
            "candidateYearEvaluations":year_checks+initial.get("candidateCount",0)*len(initial.get("baseline",{}).get("yearly",{})),
            "state":"research" if s else "not_started",
            "comparison":comparison,"history":history,"shadow":shadow_public,
            "rawRacing":{"coverage":load(ROOT/"data/history_cache/raw_racing/coverage.json"),
                         "research":load(ROOT/"data/history_cache/raw_racing/research.json")},
            "initialFactorCoverage":initial.get("factorCoverage",{}),
            "production":{"events":prod["events"],"monitor":load(gate_root/"monitor.json"),"automaticGate":True},
            "productionPromoted":any(e["event"]=="promote" for e in prod["events"])}

def main():
    p=argparse.ArgumentParser();p.add_argument("--output",required=True,type=Path);a=p.parse_args()
    d=build()
    a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_text(json.dumps(d,ensure_ascii=False,separators=(",",":"),allow_nan=False)+"\n",encoding="utf-8")
    print("Logic Lab dashboard",d["round"],d["completedTasks"],"/",d["totalTasks"],"candidates",d["candidateEvaluations"])

if __name__=="__main__":main()
