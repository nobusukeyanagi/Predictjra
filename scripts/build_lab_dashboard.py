#!/usr/bin/env python3
"""Build a compact public dashboard from committed research checkpoints.

Standard library only. No raw race features or shadow picks are copied.
The dashboard never edits the research or production data.
"""
from pathlib import Path
from datetime import datetime, timezone
import argparse, json, subprocess, math
from core.policy import BASE_RESEARCH_YEARS, VALIDATION_START, GROUP_SIZE, CATEGORY_SIZE, RESEARCH_CATEGORIES, research_year, validation_year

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

# The score is an absolute percentage, not a difference from R0.
def mean_roi(row):
    if not row:return None
    win,tri=row.get("winROI"),row.get("triROI")
    if not all(isinstance(v,(int,float)) and math.isfinite(v) for v in (win,tri)):return None
    return (win+tri)/2

def research_score(candidate):
    return mean_roi(totals(candidate.get("development")))

def ranked_for_research(report):
    def key(c):
        value=research_score(c)
        return (-value if value is not None else math.inf,c["id"])
    return sorted(report.get("ranked") or [],key=key)

def best_for_research(report):
    records=ranked_for_research(report)
    previous=report.get("champion")
    if previous and research_score(previous) is not None:
        if not records or research_score(records[0]) is None or research_score(previous)>research_score(records[0]):
            return previous
    return records[0] if records else previous

def compact(c,number=None):
    if not c:return None
    return {"id":c["id"],"theoryNumber":number,"spec":c.get("spec",{}),"category":c.get("category"),"origin":c.get("origin"),"score":research_score(c),
            "gate":c.get("gate"),"development":totals(c.get("development")),
            "check":totals(c.get("check")),
            "yearly":{str(y):totals(t) for y,t in c.get("yearly",{}).items()}}

def baselines(report,round_path=None):
    if not report:return {}
    if round_path:
        return {str(y):totals(load(round_path/f"{y}.json",{}).get("totals",{}).get("baseline"))
                for y in report.get("developmentYears",[])+report.get("checkYears",[])}
    return {str(y):totals(t) for y,t in report.get("baseline",{}).get("yearly",{}).items()}

def total_score(candidate,base=None):
    years=candidate.get("yearly",{})
    if not years or (base is not None and set(years)!=set(base)) or any(not v for v in years.values()):return None
    values=[]
    for kind in ("win","tri"):
        stake=sum(v[kind+"Stake"] for v in years.values())
        if not stake or any(v.get(kind+"ROI") is None for v in years.values()):return None
        values.append(sum(v[kind+"Stake"]*v[kind+"ROI"] for v in years.values())/stake)
    return sum(values)/2

def theory_numbers(number,plan):
    # JSON preserves the immutable plan's insertion order (generation order).
    # Rank order must never be used to assign a number.
    return {key:f"R{number}-{i:02d}" for i,key in enumerate(plan.get("specs",{}),1)}

def validation_end(report):
    """Use the evaluated snapshot, not newer or unpublished race data."""
    if not report:return None
    years=report.get("checkYears",[])
    if not years:return None
    if max(years)==2025:return "2025-12-31"
    commit=report.get("sourceCommit")
    if not commit:return None
    try:
        race_data=json.loads(subprocess.check_output(
            ["git","show",commit+":data/races.json"],cwd=ROOT))
    except (subprocess.SubprocessError,ValueError):
        return None
    days=[d["date"] for d in race_data.get("days",[])
          if d.get("date","")[:4].isdigit() and int(d["date"][:4]) in years
          and d.get("races") and all(r.get("result") and r.get("status") in
              ("hit","miss","result-only") for r in d["races"])]
    return max(["2025-12-31",*days])

def group_progress(plan,year_totals,expanded_records,years,complete=False):
    categories=RESEARCH_CATEGORIES
    groups={}
    controls=set(plan.get("controls",[]))
    for category in categories:
        keys=[k for k in plan.get("specs",{}) if k not in controls and plan.get("categories",{}).get(k)==category]
        entries=[]
        for offset in range(0,len(keys),GROUP_SIZE):
            chunk=keys[offset:offset+GROUP_SIZE]
            checks=sum(1 for k in chunk for y in years if complete or
                       (str(y) in expanded_records.get(k,{}) if category.startswith("index") else k in year_totals.get(y,{})))
            total=len(chunk)*len(years)
            entries.append({"done":checks,"total":total,"complete":bool(total and checks==total)})
        groups[category]=entries
    return groups

def build():
    s=load(STORE/"state.json",{})
    initial=load(INITIAL,{})
    current=round_number(s) if s else 1;years=s.get("years",[])
    rounds=[];history=[];verified_candidates=0;year_checks=0
    paths=[((int(p.parent.name)-1)*LEGACY_ROUNDS+int(p.name)+1,p)
           for p in (STORE/"epochs").glob("*/*") if p.is_dir() and p.name.isdigit() and p.parent.name.isdigit()]
    paths.extend((int(p.name),p) for p in (STORE/"rounds").glob("*") if p.is_dir() and p.name.isdigit())
    by_round={};first_numbers={};last_numbers={};champion_numbers={}
    research_best=None;overall_best=None;validation_best=None
    gate_root=STORE/"promotion"
    latest=load(STORE/"latest.json")
    latest_number=round_number(latest) if latest else None
    research_years=latest.get("developmentYears",list(BASE_RESEARCH_YEARS)) if latest else list(BASE_RESEARCH_YEARS)
    import research_period as extension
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
        count=len(plan.get("specs",{}))-len(plan.get("controls",[]))
        expanded_total=0;expanded_done=0
        if plan.get("researchMode")=="integrated-v3":
            controls=set(plan.get("controls",[]))
            expanded={k for k,v in plan["specs"].items() if v.get("family")=="expanded" and k not in controls}
            expanded_total=len(expanded)
            saved=load(rp/"expanded.json",{}) or {}
            expanded_done=len(expanded & set(saved.get("records",{})))
            year_checks+=len(ys)*(count-expanded_total)+len(years)*expanded_done
        else:year_checks+=len(ys)*count
        if report:
            verified_candidates+=report.get("candidateCount",0)
            last_numbers.update(numbers)
            c=report.get("champion")
            label=last_numbers.get(c["id"]) if c else None
            champion_numbers[number]=label
            base=baselines(report,rp)
            ranked=ranked_for_research(report) if number==latest_number else (report.get("ranked") or [])
            # Historical selections and actual decisions remain as recorded; all scores use the new formula.
            first_compact=None
            for idx,item in enumerate(ranked):
                candidate=compact(item,numbers.get(item["id"]) or first_numbers.get(item["id"]))
                candidate["totalScore"]=total_score(candidate,base)
                entry={"round":number,"champion":candidate,"baseline":base,"sourceCommit":report.get("sourceCommit")}
                check_years=[str(y) for y in report.get("checkYears",[])]
                candidate["checkScore"]=total_score({"yearly":{y:candidate["yearly"].get(y) for y in check_years}})
                if candidate["checkScore"] is not None and (validation_best is None or candidate["checkScore"]>validation_best["champion"]["checkScore"]):
                    validation_best=entry
                if idx==0:first_compact=candidate
                if report.get("developmentYears",list(BASE_RESEARCH_YEARS))==research_years and candidate["score"] is not None and (research_best is None or candidate["score"]>research_best["champion"]["score"]):
                    research_best=entry
                if report.get("developmentYears",list(BASE_RESEARCH_YEARS))==research_years and candidate["totalScore"] is not None and (overall_best is None or candidate["totalScore"]>overall_best["champion"]["totalScore"]):
                    overall_best=entry
            decision=load(gate_root/"decisions"/f"{number}.json",{})
            if number!=latest_number and decision.get("historical",{}).get("policy") in ("mean-roi-v1","annual-majority-v2","score-majority-v3","score-majority-v4","score-majority-v5","score-majority-v6","period-score-v7"):
                selected=next((item for item in ranked if item["id"]==decision.get("id")),None)
                if selected:
                    first_compact=compact(selected,numbers.get(selected["id"]) or first_numbers.get(selected["id"]))
                    first_compact["totalScore"]=total_score(first_compact,base)
            history.append({"round":number,"candidateCount":report.get("candidateCount"),
                            "champion":first_compact,"sourceCommit":report.get("sourceCommit"),
                            "adoptionStatus":decision.get("status") if first_compact and decision.get("id")==first_compact["id"] else None})
        if number==current:
            decision=load(gate_root/"decisions"/f"{number}.json",{})
            ranked=ranked_for_research(report or {})
            adoption_complete=bool(ranked and decision.get("id")==ranked[0]["id"] and decision.get("status") not in (None,"pending","comparison_pending"))
            current_year_totals={y["year"]:load(rp/f'{y["year"]}.json',{}).get("totals",{}) for y in ys}
            expanded_records=(load(rp/"expanded.json",{}) or {}).get("records",{})
            progress=group_progress(plan,current_year_totals,expanded_records,years,bool(report))
            rounds.append({"round":number,"candidateCount":count,"years":ys,"complete":bool(report),"groupProgress":progress,
                           "adoptionComplete":adoption_complete,"sourceCommit":plan.get("sourceCommit"),"expandedTotal":expanded_total,"expandedDone":expanded_done})
    completed=len(history)
    latest=load(STORE/"latest.json")
    rp=report_path(latest) if latest else None
    report=latest or initial
    if latest:
        n=round_number(latest)
        baseline=baselines(latest,rp)
        candidates=[compact(x,by_round.get(n,{}).get(x["id"]) or first_numbers.get(x["id"])) for x in ranked_for_research(latest)]
        for x in candidates:x["totalScore"]=total_score(x,baseline)
        champion=candidates[0] if candidates else None
        comparison={"label":f"ラウンド{n}","champion":champion,"researchBest":research_best,
                    "overallBest":overall_best,"validationBest":validation_best,"baseline":baseline,"candidates":candidates,
                    "sourceCommit":latest.get("sourceCommit"),"researchYears":research_years,"gate":champion.get("gate") if champion else None}
    elif initial:
        champion=compact(initial.get("finalist"))
        comparison={"label":"初回72候補比較（継続研究前）","champion":champion,"baseline":baselines(initial),
                    "candidates":[compact(c) for c in initial.get("ranked",[])],"gate":initial.get("retrospectiveGatePassed")}
    else:comparison=None
    if comparison:comparison["validationEnd"]=validation_end(report)
    try:
        updated=subprocess.check_output(["git","log","-1","--format=%cI","--","data/history_cache/continuous_lab","data/history_cache/logic_lab"],cwd=ROOT,text=True).strip() or None
    except subprocess.SubprocessError:updated=None
    gate_root=STORE/"promotion"
    gate=load(gate_root/"summary.json",{})
    prod=load(gate_root/"production.json",{"events":[]})
    shadow_public=None
    if gate.get("mode")=="historical-only" and comparison and comparison.get("champion") and gate.get("id")==comparison["champion"]["id"] and latest and gate.get("round")==round_number(latest):
        shadow_public={k:gate.get(k) for k in ("id","status","historical","historicalScore","effectiveDate")}
        n=gate.get("round")
        shadow_public["theoryNumber"]=by_round.get(n,{}).get(gate["id"]) or first_numbers.get(gate["id"])
        if gate.get("historical",{}).get("policy")!="period-score-v7":shadow_public=None
    if shadow_public is not None:
        shadow_public["historicalResults"]={p:{k:totals(t) for k,t in v.items()}
                                             for p,v in gate.get("historicalResults",{}).items()}
    # Retain the score from the actual adoption report, even when a later
    # research round does not include the currently active production theory.
    adoption_scores={}
    round_paths=dict(paths)
    for event in prod["events"]:
        key=event["id"]
        if key=="unified-d3-main-v1":
            event["theoryNumber"]="R0"
            event["totalScore"]=total_score({"yearly":comparison.get("baseline",{})}) if comparison else None
            continue
        event["theoryNumber"]=first_numbers.get(key)
        if event["event"]=="promote":
            n=event.get("reason",{}).get("round")
            rp=round_paths.get(n)
            report=load(rp/"report.json",{}) if rp else {}
            candidate=next((x for x in report.get("ranked",[]) if x["id"]==key),None)
            if candidate is None and (report.get("champion") or {}).get("id")==key:
                candidate=report["champion"]
            if candidate and rp:
                event["theoryNumber"]=by_round.get(n,{}).get(key) or event["theoryNumber"]
                adoption_scores[key]=(event["theoryNumber"],total_score(compact(candidate),baselines(report,rp)))
        event["theoryNumber"],event["totalScore"]=adoption_scores.get(key,(event["theoryNumber"],None))
    if comparison:
        event=prod["events"][-1] if prod["events"] else {"id":"unified-d3-main-v1","theoryNumber":"R0"}
        key=event["id"]
        number=event.get("theoryNumber") or key
        adopted={"id":key,"theoryNumber":number,"yearly":{}}
        same_snapshot=False
        if key=="unified-d3-main-v1":
            adopted["yearly"]=comparison.get("baseline",{})
            same_snapshot=True
        elif latest:
            item=next((x for x in latest.get("ranked",[]) if x["id"]==key),None)
            if item is None:item=latest.get("controls",{}).get(key)
            if item:
                adopted=compact(item,number)
                same_snapshot=True
            else:
                original=next((e for e in reversed(prod["events"]) if e["id"]==key and e["event"]=="promote"),None)
                n=(original or {}).get("reason",{}).get("round")
                path=round_paths.get(n)
                old=load(path/"report.json",{}) if path else {}
                item=next((x for x in old.get("ranked",[]) if x["id"]==key),None)
                if item:adopted=compact(item,number)
        adopted["sameSnapshot"]=same_snapshot
        comparison["adopted"]=adopted
    current_round=next((x for x in rounds if x["round"]==current),None)
    tasks=len(current_round["years"]) if current_round else 0
    return {"version":1,"publishedAt":datetime.now(timezone.utc).isoformat(),"checkpointAt":updated,
            "round":current,"completedRounds":completed,
            "years":years,"completedTasks":tasks,"totalTasks":len(years)+1,
            "periods":{"researchYears":[y for y in years if research_year(y)] or research_years,
                       "validationYears":[y for y in years if validation_year(y)],
                       "validationStartYear":VALIDATION_START,"researchFixed":False,
                       "categorySize":CATEGORY_SIZE,"groupSize":GROUP_SIZE,
                       "targetStartYear":extension.target_start(prod),
                       "extensionYear":extension.next_year(prod,extension.registry(ROOT)),
                       "verifiedYears":extension.ready_years(ROOT)},
            "rounds":rounds,"candidateEvaluations":verified_candidates+initial.get("candidateCount",0),
            "candidateYearEvaluations":year_checks+initial.get("candidateCount",0)*len(initial.get("baseline",{}).get("yearly",{})),
            "state":"research" if s else "not_started",
            "comparison":comparison,"history":history,"shadow":shadow_public,
            "rawRacing":{"coverage":load(ROOT/"data/history_cache/raw_racing/coverage.json"),
                         "research":load(ROOT/"data/history_cache/raw_racing/research.json")},
            "initialFactorCoverage":initial.get("factorCoverage",{}),
            "production":{"events":prod["events"],"monitor":load(gate_root/"monitor.json"),"automaticGate":True,
                          "replay":load(ROOT/"data/history_cache/production_replay/manifest.json")},
            "productionPromoted":any(e["event"]=="promote" for e in prod["events"])}

def main():
    p=argparse.ArgumentParser();p.add_argument("--output",required=True,type=Path);a=p.parse_args()
    d=build()
    a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_text(json.dumps(d,ensure_ascii=False,separators=(",",":"),allow_nan=False)+"\n",encoding="utf-8")
    print("Logic Lab dashboard",d["round"],d["completedTasks"],"/",d["totalTasks"],"candidates",d["candidateEvaluations"])

if __name__=="__main__":main()
