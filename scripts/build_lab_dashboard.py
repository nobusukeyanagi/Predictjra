#!/usr/bin/env python3
"""Build a compact public dashboard from committed research checkpoints.

Standard library only. No raw race features or shadow picks are copied.
The dashboard never edits the research or production data.
"""
from pathlib import Path
from datetime import datetime, timezone
import argparse, json, subprocess, math, re
from statistics import median
from core.policy import BASE_RESEARCH_YEARS, VALIDATION_START, LIVE_HISTORY_START, GROUP_SIZE, CATEGORY_SIZE, RESEARCH_CATEGORIES, research_year, validation_year
from core.json_io import read_json
from core.schema_versions import DASHBOARD_VERSION
# Keep former dashboard imports available to existing callers and tests.
from core.research_metrics import ratio, totals, mean_roi, research_score, ranked_for_research, best_for_research, total_score

ROOT=Path(__file__).resolve().parents[1]
STORE=ROOT/"data/history_cache/continuous_lab"
INITIAL=ROOT/"data/history_cache/logic_lab/report.json"
LEGACY_ROUNDS=8
PUBLIC_ROUND_START=109


CATEGORY_LABELS={"selection-evolve":"選馬理論進化","selection-explore":"選馬理論探索","index-evolve":"指数理論進化","index-explore":"指数理論探索"}

def summary_evidence(round_no,report,candidates,base):
    groups={}
    for key in RESEARCH_CATEGORIES:
        items=[c for c in candidates if c.get("category")==key and isinstance(c.get("score"),(int,float))]
        if not items:continue
        scores=[c["score"] for c in items]
        checks=[c["checkScore"] for c in items if isinstance(c.get("checkScore"),(int,float))]
        gaps={}
        for y in map(str,report.get("developmentYears",[])):
            for metric,label in (("winROI","単勝"),("triROI","三連単")):
                ref=(base.get(y) or {}).get(metric)
                vals=[(c["yearly"].get(y) or {}).get(metric) for c in items]
                vals=[v for v in vals if isinstance(v,(int,float))]
                if isinstance(ref,(int,float)) and len(vals)>=max(3,len(items)//2):
                    gaps[y+"年"+label]=median(vals)-ref
        groups[key]={"median":median(scores),"best":max(scores),"spread":max(scores)-min(scores),
                     "check":median(checks) if checks else None,"gaps":gaps}
    return {"round":round_no,"snapshot":report.get("sourceCommit"),"groups":groups,
            "researchYears":report.get("developmentYears",[]),"checkYears":report.get("checkYears",[])}

def round_summary(current,previous):
    """Material changes only; never repeat counts, rank or the gate verdict."""
    groups=current["groups"]
    if not groups:return ""
    comparable=[p for p in previous if p["snapshot"]==current["snapshot"] and p.get("researchYears")==current.get("researchYears") and p.get("checkYears")==current.get("checkYears")][-10:]
    texts=[]
    changes=[]
    for key,g in groups.items():
        prior=[p["groups"][key] for p in comparable if key in p["groups"]]
        if len(prior)>=3:
            delta=g["median"]-median([x["median"] for x in prior])
            top=g["best"]-max(x["best"] for x in prior)
            changes.append((abs(delta),key,delta,top,prior))
    changes.sort(reverse=True)
    for _,key,delta,top,prior in changes[:2]:
        label=CATEGORY_LABELS[key]
        if abs(delta)>=1 and (abs(groups[key]["median"]-prior[-1]["median"])>=.5 or top>=.5):
            text=f"{label}の研究評価中央値は、同じ対象レースの直近{len(prior)}回の中央値に対し{abs(delta):.2f}ポイント{'上昇' if delta>0 else '低下'}した。"
            if top>=.5:text+=f"首位水準も過去{len(prior)}回の最高値を{top:.2f}ポイント更新しており、区分全体の改善と上限の伸長が同時に見られる。" if delta>0 else f"一方で最高水準は{top:.2f}ポイント更新しており、区分内の成績差が拡大している可能性がある。"
            elif delta>0:text+="ただし最高水準の明確な更新はなく、上限の突破よりも候補全体の底上げが中心となっている。"
            texts.append(text)
    validations=[]
    for key,g in groups.items():
        prior=[p["groups"][key]["check"] for p in comparable if key in p["groups"] and p["groups"][key]["check"] is not None]
        if len(prior)>=3 and g["check"] is not None:
            delta=g["check"]-median(prior)
            if abs(delta)>=1 and abs(g["check"]-prior[-1])>=.5:validations.append((abs(delta),key,delta,len(prior)))
    if validations:
        _,key,delta,n=max(validations)
        texts.append(f"{CATEGORY_LABELS[key]}では判定評価の中央値が直近{n}回の水準から{abs(delta):.2f}ポイント{'改善' if delta>0 else '悪化'}した。研究期間の伸びが判定期間にも再現するかを引き続き見極める必要がある。")
    weaknesses=[]
    for key,g in groups.items():
        for metric,gap in g["gaps"].items():
            previous_gaps=[p["groups"].get(key,{}).get("gaps",{}).get(metric) for p in comparable]
            previous_gaps=[v for v in previous_gaps if v is not None]
            if gap<=-5 and len(previous_gaps)>=3 and sum(v<=-5 for v in previous_gaps)>=len(previous_gaps)*.7:
                # An unchanged weakness is not a fresh finding on every round.
                if abs(gap-previous_gaps[-1])>=1 or sum(v<=-5 for v in previous_gaps)==3:
                    weaknesses.append((gap,key,metric,median(previous_gaps)))
    if weaknesses:
        gap,key,metric,prior=min(weaknesses)
        trend=gap-prior
        texts.append(f"{CATEGORY_LABELS[key]}の{metric}は比較基準を中央値で{abs(gap):.2f}ポイント下回る弱点が継続している。"+(f"過去の中央値より{abs(trend):.2f}ポイント{'改善' if trend>0 else '悪化'}している。" if abs(trend)>=1 else "同じ条件での収益性改善が課題となる。"))
    if not texts:
        if len(comparable)<3:
            return "同じ対象レースで比較できる過去ラウンドがまだ少なく、時系列の改善・停滞を判断できる段階ではない。"
        return f"同じ対象レースの直近{len(comparable)}ラウンドとの比較では、特筆すべき新たな変化は確認できなかった。"
    result=""
    for t in texts:
        if len(result)+len(t)>350:
            for sentence in t.split("。"):
                if sentence and len(result)+len(sentence)+1<=350:result+=sentence+"。"
            break
        result+=t
    return result

def public_round(number):
    """Public numbering only; never use to locate a frozen research record."""
    return number-PUBLIC_ROUND_START+1 if type(number) is int and number>=PUBLIC_ROUND_START else None


def public_theory_label(label):
    if not isinstance(label,str):return label
    match=re.fullmatch(r'R(\d+)-(\d+)',label)
    if not match:return label  # R0 and non-round identifiers
    number=public_round(int(match[1]))
    return f'R{number}-{match[2]}' if number is not None else '旧研究理論'

def round_number(record):
    return (int(record['epoch'])-1)*LEGACY_ROUNDS+int(record['round'])+1 if 'epoch' in record else int(record['round'])

def report_path(record):
    if record.get('legacyPath'):return STORE/record['legacyPath']
    if 'epoch' in record:return STORE/'epochs'/str(record['epoch'])/str(record['round'])
    return STORE/'rounds'/str(record['round'])

def load(p,default=None):
    return read_json(p,default)

def current_parent_evidence(plan, current, saved):
    """Use the frozen plan to confirm parent membership and selection roles."""
    result={category:[] for category in RESEARCH_CATEGORIES}
    if plan.get("round")!=current:return result
    evidence=plan.get("parentEvidence") or {}
    for category in result:
        for item in (saved.get("pools") or {}).get(category,[]):
            key=item.get("id");record=evidence.get(key) or {}
            role=record.get("parentRole")
            if role not in ("score","temporal","diversity"):continue
            if role!=item.get("parentRole") or record.get("score")!=item.get("score") or record.get("snapshot")!=item.get("snapshot"):continue
            result[category].append({"id":key,"parentRole":role,"researchScore":record.get("score"),"snapshot":record.get("snapshot")})
    return result

def match_parent_record(parent, candidate, snapshot):
    """The displayed validation score must come from the parent's own evaluation."""
    score=candidate.get("score");target=parent.get("researchScore")
    return (isinstance(score,(int,float)) and isinstance(target,(int,float))
            and math.isclose(score,target,rel_tol=1e-12,abs_tol=1e-9)
            and (not parent.get("snapshot") or snapshot==parent["snapshot"]))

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

def theory_numbers(number,plan):
    # JSON preserves the immutable plan's insertion order (generation order).
    # Rank order must never be used to assign a number.
    return {key:public_theory_label(f"R{number}-{i:02d}") for i,key in enumerate(plan.get("specs",{}),1)}

def validation_end(report):
    """Use the evaluated snapshot, not newer or unpublished race data."""
    if not report:return None
    years=report.get("checkYears",[])
    if not years:return None
    archived_end=f"{max((y for y in years if y<LIVE_HISTORY_START),default=VALIDATION_START)}-12-31"
    if max(years)<LIVE_HISTORY_START:return archived_end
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
    return max([archived_end,*days])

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
    current=round_number(s) if s else 1;years=s.get("years",[])
    from research_maintenance import pause_after
    maintenance_boundary=pause_after(ROOT)
    maintenance_paused=bool(s and maintenance_boundary is not None and current>maintenance_boundary)
    rounds=[];history=[];summary_history=[];verified_candidates=0;year_checks=0
    paths=[((int(p.parent.name)-1)*LEGACY_ROUNDS+int(p.name)+1,p)
           for p in (STORE/"epochs").glob("*/*") if p.is_dir() and p.name.isdigit() and p.parent.name.isdigit()]
    paths.extend((int(p.name),p) for p in (STORE/"rounds").glob("*") if p.is_dir() and p.name.isdigit())
    by_round={};first_numbers={};last_numbers={};champion_numbers={}
    parent_groups=current_parent_evidence(load(STORE/"rounds"/str(current)/"plan.json",{}) or {},current,load(STORE/"elite_pools.json",{}) or {})
    parent_by_id={e["id"]:e for entries in parent_groups.values() for e in entries}
    parent_matches={}
    research_best=None;overall_best=None;validation_best=None
    gate_root=STORE/"promotion"
    latest=load(STORE/"latest.json")
    latest_number=round_number(latest) if latest else None
    if public_round(latest_number) is None:latest=None;latest_number=None
    research_years=latest.get("developmentYears",list(BASE_RESEARCH_YEARS)) if latest else list(BASE_RESEARCH_YEARS)
    import research_period as extension
    for number,rp in sorted(paths):
        if public_round(number) is None:continue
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
            first_compact=None;summary_candidates=[]
            for idx,item in enumerate(ranked):
                candidate=compact(item,numbers.get(item["id"]) or first_numbers.get(item["id"]))
                candidate["totalScore"]=total_score(candidate,base)
                entry={"round":public_round(number),"champion":candidate,"baseline":base,"sourceCommit":report.get("sourceCommit")}
                check_years=[str(y) for y in report.get("checkYears",[])]
                candidate["checkScore"]=total_score({"yearly":{y:candidate["yearly"].get(y) for y in check_years}})
                summary_candidates.append(candidate)
                parent=parent_by_id.get(item["id"])
                if parent and match_parent_record(parent,candidate,report.get("researchManifest",{}).get("historicalFingerprint")):
                    parent_matches[item["id"]]={"theoryNumber":candidate["theoryNumber"],"checkScore":candidate["checkScore"]}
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
            evidence=summary_evidence(public_round(number),report,summary_candidates,base)
            summary=round_summary(evidence,summary_history)
            summary_history.append(evidence)
            history.append({"round":public_round(number),"candidateCount":report.get("candidateCount"),
                            "summary":summary,
                            "champion":first_compact,"sourceCommit":report.get("sourceCommit"),
                            "adoptionStatus":decision.get("status") if first_compact and decision.get("id")==first_compact["id"] else None})
        if number==current:
            decision=load(gate_root/"decisions"/f"{number}.json",{})
            ranked=ranked_for_research(report or {})
            adoption_complete=bool(ranked and decision.get("id")==ranked[0]["id"] and decision.get("status") not in (None,"pending","comparison_pending"))
            current_year_totals={y["year"]:load(rp/f'{y["year"]}.json',{}).get("totals",{}) for y in ys}
            expanded_records=(load(rp/"expanded.json",{}) or {}).get("records",{})
            progress=group_progress(plan,current_year_totals,expanded_records,years,bool(report))
            rounds.append({"round":public_round(number),"candidateCount":count,"years":ys,"complete":bool(report),"groupProgress":progress,
                           "adoptionComplete":adoption_complete,"sourceCommit":plan.get("sourceCommit"),"expandedTotal":expanded_total,"expandedDone":expanded_done})
    parent_pools={category:[{"id":e["id"],"parentRole":e["parentRole"],"researchScore":e["researchScore"],
                              "theoryNumber":parent_matches.get(e["id"],{}).get("theoryNumber") or first_numbers.get(e["id"]) or "旧研究理論",
                              "checkScore":parent_matches.get(e["id"],{}).get("checkScore")} for e in entries]
                  for category,entries in parent_groups.items()}
    completed=len(history)
    rp=report_path(latest) if latest else None
    report=latest
    if latest:
        n=round_number(latest)
        baseline=baselines(latest,rp)
        candidates=[compact(x,by_round.get(n,{}).get(x["id"]) or first_numbers.get(x["id"])) for x in ranked_for_research(latest)]
        for x in candidates:x["totalScore"]=total_score(x,baseline)
        champion=candidates[0] if candidates else None
        comparison={"label":f"ラウンド{public_round(n)}","champion":champion,"researchBest":research_best,
                    "overallBest":overall_best,"validationBest":validation_best,"baseline":baseline,"candidates":candidates,
                    "sourceCommit":latest.get("sourceCommit"),"researchYears":research_years,"gate":champion.get("gate") if champion else None}
    else:comparison=None
    if comparison:
        comparison["validationEnd"]=validation_end(report)
        entry=next((h for h in reversed(history) if h["round"]==public_round(round_number(report))),None)
        if entry:comparison["roundSummary"]={"round":entry["round"],"text":entry["summary"]}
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
                event["theoryNumber"]=by_round.get(n,{}).get(key) or (public_theory_label(f"R{n}-01") if public_round(n) is None and type(n) is int else event["theoryNumber"])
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
    # The browser needs only event identity, dates, labels and originating round.
    # Never expose runtime manifests or previous/private inference configurations.
    public_events=[]
    for event in prod["events"]:
        item={k:event[k] for k in ("id","eventId","event","effectiveDate","createdAt","theoryNumber","totalScore") if k in event}
        reason=event.get("reason",{})
        item["reason"]={k:reason[k] for k in ("eventId",) if k in reason}
        if public_round(reason.get("round")) is not None:item["reason"]["round"]=public_round(reason["round"])
        public_events.append(item)
    replay=load(ROOT/"data/history_cache/production_replay/manifest.json")
    public_replay={k:replay[k] for k in ("version","eventId","id","theoryNumber","snapshotId") if k in replay} if replay else None
    if public_replay and "theoryNumber" in public_replay:public_replay["theoryNumber"]=public_theory_label(public_replay["theoryNumber"])
    display_round=public_round(current) or 1
    current_round=next((x for x in rounds if x["round"]==display_round),None)
    tasks=len(current_round["years"]) if current_round else 0
    return {"version":DASHBOARD_VERSION,"publishedAt":datetime.now(timezone.utc).isoformat(),"checkpointAt":updated,
            "round":display_round,"completedRounds":completed,
            "years":years,"completedTasks":tasks,"totalTasks":len(years)+1,
            "periods":{"researchYears":[y for y in years if research_year(y)] or research_years,
                       "validationYears":[y for y in years if validation_year(y)],
                       "validationStartYear":VALIDATION_START,"researchFixed":False,
                       "categorySize":CATEGORY_SIZE,"groupSize":GROUP_SIZE,
                       "targetStartYear":extension.target_start(prod),
                       "extensionYear":extension.next_year(prod,extension.registry(ROOT)),
                       "verifiedYears":extension.ready_years(ROOT)},
            "rounds":rounds,"candidateEvaluations":verified_candidates,
            "candidateYearEvaluations":year_checks,
            "state":"paused" if maintenance_paused else "research" if s else "not_started",
            "maintenance":{"paused":maintenance_paused,"pauseAfterRound":public_round(maintenance_boundary)},
            "comparison":comparison,"history":history,"parentPools":parent_pools,"shadow":shadow_public,
            "rawRacing":{"coverage":load(ROOT/"data/history_cache/raw_racing/coverage.json")},
            "production":{"events":public_events,"monitor":load(gate_root/"monitor.json"),"automaticGate":True,
                          "replay":public_replay},
            "productionPromoted":any(e["event"]=="promote" for e in prod["events"])}

def main():
    p=argparse.ArgumentParser();p.add_argument("--output",required=True,type=Path);a=p.parse_args()
    d=build()
    a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_text(json.dumps(d,ensure_ascii=False,separators=(",",":"),allow_nan=False)+"\n",encoding="utf-8")
    print("Logic Lab dashboard",d["round"],d["completedTasks"],"/",d["totalTasks"],"candidates",d["candidateEvaluations"])

if __name__=="__main__":main()
