#!/usr/bin/env python3
"""Build a compact public dashboard from committed research checkpoints.

Standard library only. No raw race features or shadow picks are copied.
The dashboard never edits the research or production data.
"""
from pathlib import Path
from datetime import datetime, timezone, timedelta
import argparse, json, subprocess, math, re, os, base64
from urllib.request import Request, urlopen
from urllib.parse import urlencode
from statistics import median
from core.policy import BASE_RESEARCH_YEARS, VALIDATION_START, LIVE_HISTORY_START, GROUP_SIZE, CATEGORY_SIZE, RESEARCH_CATEGORIES, research_year, validation_year, category_size, group_size, category_counts, PAIRED_INDEX_START
from core.json_io import read_json
from core.schema_versions import DASHBOARD_VERSION
from core.race_data_coverage import combined_coverage
# Keep former dashboard imports available to existing callers and tests.
from core.research_metrics import ratio, totals, mean_roi, research_score, ranked_for_research, best_for_research, total_score

ROOT=Path(__file__).resolve().parents[1]
STORE=ROOT/"data/history_cache/continuous_lab"
INITIAL=ROOT/"data/history_cache/logic_lab/report.json"
LEGACY_ROUNDS=8


def public_round(number):
    """Canonical round number (identical to the public number)."""
    return number if type(number) is int and number>=1 else None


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
    from core.research_generation import PARENT_POOLS,shared_parents
    shared=shared_parents(plan.get("generationPolicy"))
    result={category:[] for category in (PARENT_POOLS if shared else RESEARCH_CATEGORIES)}
    if plan.get("round")!=current:return result
    evidence=plan.get("parentEvidence") or {}
    if shared:
        # New plans freeze exact membership and role, independently of the mutable pool archive.
        for key,record in evidence.items():
            category=record.get("parentPool");role=record.get("parentRole")
            if category not in result or role not in ("score","temporal","diversity"):continue
            result[category].append({"id":key,"parentRole":role,"researchScore":record.get("score"),"snapshot":record.get("snapshot"),**{k:record[k] for k in ("category","parentSlot") if k in record}})
        return result
    for category in result:
        for item in (saved.get("pools") or {}).get(category,[]):
            key=item.get("id");record=evidence.get(key) or {}
            role=record.get("parentRole")
            if role not in ("score","temporal","diversity"):continue
            if role!=item.get("parentRole") or record.get("score")!=item.get("score") or record.get("snapshot")!=item.get("snapshot"):continue
            result[category].append({"id":key,"parentRole":role,"researchScore":record.get("score"),"snapshot":record.get("snapshot")})
    return result

def new_parent_ids(plan, previous):
    """Compare immutable parent memberships, not order or parent roles."""
    if not previous or not isinstance(previous.get("parentEvidence"),dict) or previous.get("round")!=plan.get("round",0)-1:
        return set()
    return set(plan.get("parentEvidence") or {})-set(previous["parentEvidence"])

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

def category_check_medians(report,plan):
    """Compute medians from the actual round's validation results, never infer legacy categories."""
    from core.renewal_layout import GROUPS
    groups={category:[] for category in (GROUPS if plan.get('researchMode')=='renewal-report-v1' else RESEARCH_CATEGORIES)}
    categories=plan.get("categories") or {}
    controls=set(plan.get("controls",[]))
    check_years=[str(y) for y in report.get("checkYears",[])]
    seen=set()
    for item in report.get("ranked") or []:
        key=item["id"]
        category=item.get("category") or categories.get(key)
        if key in controls or key in seen or category not in groups:
            continue
        seen.add(key)
        records=item.get("yearly",{})
        score=total_score({"yearly":{y:totals(records.get(y)) for y in check_years}})
        groups[category].append(score)
    # A category with an incomplete result must not appear as a complete median.
    return {category:median(scores) if scores and all(v is not None and math.isfinite(v) for v in scores)
            and (not categories or len(scores)==sum(c==category and k not in controls for k,c in categories.items()))
            else None for category,scores in groups.items()}

def baselines(report,round_path=None):
    if not report:return {}
    if round_path and report.get('researchMode')!='renewal-report-v1':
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
    from core.renewal_layout import GROUPS
    categories=GROUPS if plan.get('researchMode')=='renewal-report-v1' else RESEARCH_CATEGORIES
    groups={}
    controls=set(plan.get("controls",[]))
    for category in categories:
        keys=[k for k in plan.get("specs",{}) if k not in controls and plan.get("categories",{}).get(k)==category]
        entries=[]
        size=6 if category.startswith("index") and plan.get("round",0)>=PAIRED_INDEX_START and plan.get("categoryCounts",{}).get("index-evolve")==36 else plan.get("groupSize",GROUP_SIZE)
        for offset in range(0,len(keys),size):
            chunk=keys[offset:offset+size]
            checks=sum(1 for k in chunk for y in years if complete or
                       (str(y) in expanded_records.get(k,{}) if category.startswith("index") else k in year_totals.get(y,{})))
            total=len(chunk)*len(years)
            entries.append({"done":checks,"total":total,"complete":bool(total and checks==total)})
        groups[category]=entries
    return groups

def recent_round_durations(commits, limit=10):
    """Use committed state transitions, not workflow queue or page publication times."""
    durations=[]
    started=None
    for item in reversed(commits):
        commit=item.get("commit",{})
        message=commit.get("message","")
        try:
            timestamp=datetime.fromisoformat(commit["author"]["date"].replace("Z","+00:00"))
        except (KeyError,TypeError,ValueError,AttributeError):
            started=None
            continue
        if message.startswith("Logic Lab: checkpoint continuous research"):
            if started is None:
                started=timestamp
        elif message.startswith("Logic Lab: merge verified parallel research tasks"):
            if started is not None and timestamp>started:
                durations.append((timestamp-started).total_seconds())
            started=None
        else:
            # A different state transition is not evidence of a completed parallel round.
            started=None
    return durations[-limit:]


RENEWAL_FIRST_ROUND=201
RENEWAL_TIMING_SAMPLES=10
RENEWAL_INITIAL_SECONDS=20*60


def renewal_duration_map(commits, expected, started_for):
    """Verified elapsed times keyed by canonical completed round."""
    by_round={}
    duplicates=set()
    for item in commits:
        commit=item.get("commit",{})
        match=re.fullmatch(r"Renewal: complete research round (\d+)",commit.get("message","").split("\n",1)[0])
        if not match:continue
        n=int(match[1])
        if n not in expected:continue
        if n in by_round:
            duplicates.add(n)
            continue
        by_round[n]=None
        try:
            end=datetime.fromisoformat(commit["committer"]["date"].replace("Z","+00:00"))
            start=datetime.fromisoformat(started_for(n).replace("Z","+00:00"))
            seconds=(end-start).total_seconds()
            if math.isfinite(seconds) and seconds>0:by_round[n]=seconds
        except (OSError,EOFError,ValueError,TypeError,KeyError,AttributeError,OverflowError):
            continue
    return {n:round(by_round[n],3) for n in sorted(expected) if n not in duplicates and by_round.get(n) is not None}


def renewal_round_durations(commits, number, started_for):
    expected=set(range(max(RENEWAL_FIRST_ROUND,number-RENEWAL_TIMING_SAMPLES),number))
    return list(renewal_duration_map(commits,expected,started_for).values())


def renewal_started_at(n, store=None):
    """Read only actual frozen sessions that also have a committed final report."""
    from core.renewal_envelope import read_envelope
    store=STORE if store is None else Path(store)
    session=store/"renewal_sessions"/str(n)
    records=store/"rounds"/str(n)
    if not (session/"boundary.json.gz").is_file() or not (records/"report.json").is_file():
        return None
    frozen=read_envelope(session/"plan.json.gz")
    public=load(records/"plan.json",{}) or {}
    if frozen.get("round")!=n or public.get("round")!=n or not frozen.get("identity") or public.get("planIdentity")!=frozen["identity"]:
        return None
    return frozen.get("startedAt")


def renewal_timing_basis(number, durations=()):
    if number<RENEWAL_FIRST_ROUND+RENEWAL_TIMING_SAMPLES:
        return {"basis":"fixed","averageSeconds":RENEWAL_INITIAL_SECONDS,"sampleCount":0}
    count=len(durations)
    if count==RENEWAL_TIMING_SAMPLES and all(math.isfinite(s) and s>0 for s in durations):
        return {"basis":"moving","averageSeconds":round(sum(durations)/count,3),"sampleCount":count}
    # Do not mix legacy rounds or fill holes with invented samples.
    return {"basis":"fallback","averageSeconds":RENEWAL_INITIAL_SECONDS,"sampleCount":min(count,RENEWAL_TIMING_SAMPLES-1)}


def renewal_history_durations(number, completion=None):
    """Read actual final commits; never estimate or substitute old round times."""
    token=os.environ.get("GH_TOKEN")
    repo=os.environ.get("GITHUB_REPOSITORY")
    if number<=RENEWAL_FIRST_ROUND or not token or not repo:return {}
    commits=[]
    try:
        head=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip()
        page=1
        while True:
            query=urlencode({"sha":head,"path":"data/history_cache/continuous_lab/state.json","per_page":100,"page":page})
            request=Request("https://api.github.com/repos/"+repo+"/commits?"+query,
                            headers={"Authorization":"Bearer "+token,"Accept":"application/vnd.github+json"})
            with urlopen(request,timeout=8) as response:batch=json.load(response)
            if not batch:break
            commits.extend(batch)
            if len(batch)<100 or any(c.get("commit",{}).get("message","").split("\n",1)[0]=="Renewal: complete research round 201" for c in batch):break
            page+=1
    except (OSError,ValueError,TypeError,subprocess.SubprocessError) as exc:
        print("History timing partially unavailable:",type(exc).__name__)
    if completion is not None:
        matches=[c for c in commits if c.get("commit",{}).get("message","").split("\n",1)[0]==f"Renewal: complete research round {number-1}"]
        if len(matches)==1 and renewal_started_at(number-1):
            item=matches[0]
            stamp=item.get("commit",{}).get("committer",{}).get("date")
            if stamp and item.get("sha"):
                completion.update(at=stamp,sha=item["sha"],head=head)
    return renewal_duration_map(commits,set(range(RENEWAL_FIRST_ROUND,number)),renewal_started_at)


def display_clock_window(completed_at, initially_paused, changes):
    """Use the prior verified completion; subtract deliberate maintenance holds."""
    origin=datetime.fromisoformat(completed_at.replace("Z","+00:00"))
    stopped=origin if initially_paused else None
    for stamp,paused in sorted(changes,key=lambda x:datetime.fromisoformat(x[0].replace("Z","+00:00"))):
        at=datetime.fromisoformat(stamp.replace("Z","+00:00"))
        if at<origin and stopped is None:
            continue
        if paused and stopped is None:
            stopped=at
        elif not paused and stopped is not None:
            origin+=at-stopped
            stopped=None
    return {"displayStartedAt":origin.isoformat(),"displayStoppedAt":stopped.isoformat() if stopped else None}


def renewal_display_clock(number, completion, paused):
    if not completion:return {}
    at=completion["at"]
    token=os.environ.get("GH_TOKEN")
    repo=os.environ.get("GITHUB_REPOSITORY")
    path="scripts/research_maintenance.json"
    try:
        def api(endpoint,params):
            request=Request("https://api.github.com/repos/"+repo+"/"+endpoint+"?"+urlencode(params),
                            headers={"Authorization":"Bearer "+token,"Accept":"application/vnd.github+json"})
            with urlopen(request,timeout=8) as response:return json.load(response)
        def is_paused(ref):
            item=api("contents/"+path,{"ref":ref})
            cfg=json.loads(base64.b64decode(item["content"]))
            boundary=cfg.get("pauseAfterRound")
            return (boundary is not None and number>boundary) or cfg.get("renewalOperationalReady") is not True
        # Most rounds have no maintenance changes; reuse the current state then.
        changes=[]
        page=1
        while True:
            batch=api("commits",{"sha":completion["head"],"path":path,"since":at,"per_page":100,"page":page})
            changes.extend(c for c in batch if c["sha"]!=completion["sha"])
            if len(batch)<100:break
            page+=1
        if not changes:return display_clock_window(at,paused,[])
        initial=is_paused(completion["sha"])
        transitions=[(c["commit"]["committer"]["date"],is_paused(c["sha"])) for c in reversed(changes)]
        # A stale/incomplete history must not override the actual maintenance state.
        if transitions[-1][1]!=paused:raise ValueError("maintenance clock state mismatch")
        return display_clock_window(at,initial,transitions)
    except (OSError,ValueError,TypeError,KeyError,AttributeError) as exc:
        print("Display clock maintenance history unavailable:",type(exc).__name__)
        return display_clock_window(at,paused,[])


def round_timing(state, number, current_plan, current_round, history_durations=None):
    started=(current_plan.get("startedAt") or state.get("startedAt")) if current_plan and current_plan.get("round")==number else None
    result={"round":public_round(number) or 1,"startedAt":started,"averageSeconds":None,"sampleCount":0}
    renewal=number>=RENEWAL_FIRST_ROUND
    if renewal:
        result.update(renewal_timing_basis(number))
        if result["basis"]=="fixed":return result
        if history_durations is not None:
            samples=[history_durations[n] for n in range(number-10,number) if n in history_durations]
            result.update(renewal_timing_basis(number,samples))
            return result
    token=os.environ.get("GH_TOKEN")
    repo=os.environ.get("GITHUB_REPOSITORY")
    if not token or not repo:
        return result
    try:
        head=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip()
        query=urlencode({"sha":head,"path":"data/history_cache/continuous_lab/state.json","per_page":60})
        request=Request("https://api.github.com/repos/"+repo+"/commits?"+query,
                        headers={"Authorization":"Bearer "+token,"Accept":"application/vnd.github+json"})
        with urlopen(request,timeout=8) as response:
            commits=json.load(response)
        if renewal:
            result.update(renewal_timing_basis(number,renewal_round_durations(commits,number,renewal_started_at)))
        else:
            durations=recent_round_durations(commits)
            result["sampleCount"]=len(durations)
            if len(durations)==10:
                result["averageSeconds"]=round(sum(durations)/10,3)
    except (OSError,ValueError,TypeError,subprocess.SubprocessError) as exc:
        print("Round timing unavailable:",type(exc).__name__)
    return result


def build():
    s=load(STORE/"state.json",{})
    current=round_number(s) if s else 1;years=s.get("years",[])
    from research_maintenance import pause_after
    maintenance_boundary=pause_after(ROOT)
    readiness=load(ROOT/"scripts/research_maintenance.json",{}) or {}
    maintenance_paused=bool(s and ((maintenance_boundary is not None and current>maintenance_boundary)
                                  or (current>=RENEWAL_FIRST_ROUND and readiness.get("renewalOperationalReady") is not True)))
    rounds=[];history=[];verified_candidates=0;year_checks=0
    paths=[(int(p.name),p) for p in (STORE/"rounds").glob("*") if p.is_dir() and p.name.isdigit()]
    by_round={};first_numbers={};last_numbers={};champion_numbers={}
    parent_plan=load(STORE/"rounds"/str(current)/"plan.json",{}) or {}
    previous_parent_plan=load(STORE/"rounds"/str(current-1)/"plan.json",{}) or {}
    new_parents=new_parent_ids(parent_plan,previous_parent_plan) if parent_plan.get("round")==current else set()
    parent_groups=current_parent_evidence(parent_plan,current,load(STORE/"elite_pools.json",{}) or {})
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
        elif plan.get('researchMode')=='renewal-report-v1' and report:
            year_checks+=count*len(report['developmentYears']+report['checkYears'])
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
                entry={"round":public_round(number),"champion":candidate,"baseline":base,"sourceCommit":report.get("sourceCommit")}
                check_years=[str(y) for y in report.get("checkYears",[])]
                candidate["checkScore"]=total_score({"yearly":{y:candidate["yearly"].get(y) for y in check_years}})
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
            history.append({"round":public_round(number),"candidateCount":report.get("candidateCount"),
                            "champion":first_compact,"sourceCommit":report.get("sourceCommit"),
                            "categoryCheckMedians":category_check_medians(report,plan),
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
    # Five-year seed scores are separate evidence, never a historical round.
    seed=load(STORE/"parent_period_seed.json",{}) or {}
    for item in seed.get("ranked",[]):
        parent=parent_by_id.get(item["id"])
        candidate=compact(item,first_numbers.get(item["id"]))
        if parent and match_parent_record(parent,candidate,seed.get("researchManifest",{}).get("historicalFingerprint")):
            candidate["checkScore"]=total_score({"yearly":{str(y):candidate["yearly"].get(str(y)) for y in seed.get("checkYears",[])}})
            parent_matches[item["id"]]={"theoryNumber":candidate["theoryNumber"],"checkScore":candidate["checkScore"]}
    used_parents={key for lineage in (parent_plan.get("lineage") or {}).values() for key in lineage.get("parentIds",[])}
    parent_pools={category:[{"id":e["id"],"parentRole":e["parentRole"],"researchScore":e["researchScore"],
                              "newParent":e["id"] in new_parents,"usedParent":e["id"] in used_parents,"category":e.get("category"),"parentSlot":e.get("parentSlot"),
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
        from core.renewal_rule_public_v2 import candidate_slots
        slots=candidate_slots(load(rp/"plan.json",{}) if rp else {})
        for x in candidates:
            x["totalScore"]=total_score(x,baseline)
            x.update(slots.get(x["id"],{}))
        champion=candidates[0] if candidates else None
        comparison={"label":f"ラウンド{public_round(n)}","champion":champion,"researchBest":research_best,
                    "overallBest":overall_best,"validationBest":validation_best,"baseline":baseline,"candidates":candidates,
                    "sourceCommit":latest.get("sourceCommit"),"researchYears":research_years,"validationYears":latest.get("checkYears",[]),"gate":champion.get("gate") if champion else None}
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
    # Initial parents are verified evidence, not a completed R201 round.
    # A future completed boundary supplies the latest parents.
    initial=load(STORE/"renewal_initial_parents.json",{}) or {}
    renewal=None
    if initial.get("version")=="renewal-initial-parents-v1":
        from core.renewal_layout import ROLES,HEATS,heat_round_rows
        from core.renewal_envelope import read_envelope
        p=initial["parents"]
        completed_new=[]
        rule_state=None;rule_metrics={};rule_first=None
        for path in sorted((STORE/"renewal_sessions").glob("*/boundary.json.gz"),key=lambda x:int(x.parent.name)):
            n=int(path.parent.name)
            # Only a canonically completed round may alter the public parent table.
            if latest_number is None or n>latest_number or not (STORE/"rounds"/str(n)/"report.json").exists():continue
            boundary=read_envelope(path)
            if boundary.get("round")!=n:raise ValueError("invalid renewal boundary")
            p=boundary["parents"];completed_new.append(n)
            if "ruleState" in boundary:
                rule_state=boundary["ruleState"]
                rule_metrics[boundary["heat"]]=boundary["parentRules"]
                if rule_first is None:rule_first=public_round(n)
        active=current if not maintenance_paused and current>=201 and (STORE/"renewal_sessions"/str(current)/"plan.json.gz").exists() else None
        single_start=readiness.get("renewalSingleHeatStartRound")
        single=type(single_start) is int and current>=single_start
        if single:
            if rule_state is None:raise ValueError("missing single-lineage rule state")
            if len(p["score"])==3:
                if current!=single_start or rule_state["heats"]["A"]["round"]!=279:raise ValueError("invalid public migration boundary")
                p={role:[p[role][0]] for role in ROLES}
                rule_state={**rule_state,"heats":{"A":rule_state["heats"]["A"]}}
            if set(rule_state["heats"])!={"A"} or any(len(p[r])!=1 for r in ROLES):raise ValueError("invalid public single-lineage state")
            public_heat_rounds={"A":{"round":active if active is not None else rule_state["heats"]["A"]["round"],"active":active is not None}}
        else:
            public_heat_rounds={r["heat"]:{"round":r["round"],"active":r["active"]} for r in heat_round_rows(completed_new,active)}
        renewal={"researchYears":initial["researchYears"],"singleLineageStart":single_start if single else None,"parents":{
            role:[{"id":e["id"],"modelId":e["modelId"],"theoryNumber":first_numbers.get(e["id"]) or last_numbers.get(e["id"]) or "旧研究理論",
                   "researchScore":e["researchScore"],"checkScore":e.get("validationScore")} for e in p[role]] for role in ROLES},
            "heatRounds":public_heat_rounds}
        if active is not None:
            active_plan=read_envelope(STORE/"renewal_sessions"/str(active)/"plan.json.gz")
            if active_plan.get("version")=="renewal-round-v2":
                # Public build uses python -S; validate the immutable checksum
                # and rule-state snapshot without importing numerical workers.
                from core.renewal_layout import fingerprint
                from core.renewal_rule_state_v2 import validate_state
                if active_plan["identity"]!=fingerprint({k:v for k,v in active_plan.items() if k!="identity"}):raise ValueError("invalid active v2 plan checksum")
                validate_state(active_plan["ruleStateBefore"])
                if rule_state is not None and active_plan["ruleStateBefore"]!=rule_state:
                    raise ValueError("public rule state differs from active plan")
                rule_state=active_plan["ruleStateBefore"]
        if rule_state is None and readiness.get("renewalRuleV2Ready") is True and current==readiness.get("renewalRuleV2StartRound"):
            from core.renewal_rule_cutover import verify_seed
            previous=read_envelope(STORE/"renewal_sessions"/str(current-1)/"boundary.json.gz")
            seed=verify_seed(STORE,current,previous)
            rule_state=seed["ruleState"];rule_metrics=seed["selections"]
        if rule_state is not None:
            from core.renewal_rule_public_v2 import public_parent_rules
            if rule_state["nextRound"]!=current:raise ValueError("public rule state round mismatch")
            renewal.update(ruleMode="shared-v2",ruleModeFirstCompleted=rule_first,
                           parentRules=public_parent_rules(rule_state,rule_metrics))
    if renewal and active is not None:
        # Only the real, committed renewal session supplies current progress.
        from core.renewal_layout import GROUPS,fingerprint
        path=STORE/"renewal_sessions"/str(current)
        plan=read_envelope(path/"plan.json.gz")
        if plan["round"]!=current or plan["identity"]!=fingerprint({k:v for k,v in plan.items() if k!="identity"}):raise ValueError("invalid active renewal plan")
        years=plan["years"]
        parent_plan={"round":current,"startedAt":plan.get("startedAt"),"categorySize":36,"categoryCounts":{g:36 for g in GROUPS},"groupSize":12}
        progress={g:[] for g in GROUPS}
        for m in plan["layout"]["models"]:
            saved=path/"workers"/(m["modelIdentity"]+".json.gz")
            complete=False
            if saved.exists():
                try:
                    w=read_envelope(saved);r=w["result"]
                    complete=(w["planIdentity"]==plan["identity"] and r["modelId"]==m["modelIdentity"] and all(t["id"] in r["records"] for t in m["theories"]))
                except (OSError,EOFError,ValueError,KeyError,TypeError):pass
            progress[m["group"]].append({"done":12*len(years) if complete else 0,"total":12*len(years),"complete":complete})
        rounds=[r for r in rounds if r["round"]!=current]
        rounds.append({"round":current,"candidateCount":108,"years":[],"complete":False,"groupProgress":progress,"adoptionComplete":False,"sourceCommit":plan["sourceCommit"]})
    completion={}
    history_durations=renewal_history_durations(current,completion)
    display_clock=renewal_display_clock(current,completion,maintenance_paused)
    for item in history:item["durationSeconds"]=history_durations.get(item["round"])
    display_round=public_round(current) or 1
    current_round=next((x for x in rounds if x["round"]==display_round),None)
    tasks=len(current_round["years"]) if current_round else 0
    return {"version":DASHBOARD_VERSION,"publishedAt":datetime.now(timezone.utc).isoformat(),"checkpointAt":updated,
            "round":display_round,"completedRounds":completed,
            "roundTiming":{**round_timing(s,current,parent_plan,current_round,history_durations),**display_clock},
            "years":years,"completedTasks":tasks,"totalTasks":len(years)+1,
            "periods":{"researchYears":[y for y in years if research_year(y)] or research_years,
                       "validationYears":[y for y in years if validation_year(y)],
                       "validationStartYear":VALIDATION_START,"researchFixed":min([y for y in years if research_year(y)] or research_years)==2020,
                       "categorySize":parent_plan.get("categorySize",category_size(current)),"groupSize":parent_plan.get("groupSize",group_size(current)),
                       "categoryCounts":parent_plan.get("categoryCounts") or ({k:list(parent_plan.get("categories",{}).values()).count(k) for k in RESEARCH_CATEGORIES} if parent_plan.get("categories") else category_counts(current)),
                       "targetStartYear":extension.target_start(prod),
                       "extensionYear":extension.next_year(prod,extension.registry(ROOT)),
                       "verifiedYears":extension.ready_years(ROOT),
                       "extensionCoverage":{str(y):extension.load(ROOT/extension.REL/str(y)/"coverage.json",{}) for y in extension.EXTENSION_YEARS},
                       "priorHistory":{k:v for k,v in extension.load(ROOT/extension.REL/"prior"/"coverage.json",{}).items() if k!="files"}},
            "rounds":rounds,"candidateEvaluations":verified_candidates,
            "candidateYearEvaluations":year_checks,
            "state":"paused" if maintenance_paused else "research" if s else "not_started",
            "maintenance":{"paused":maintenance_paused,"pauseAfterRound":public_round(maintenance_boundary)},
            "comparison":comparison,"history":history,"parentPools":parent_pools,"renewal":renewal,"shadow":shadow_public,
            "rawRacing":{"coverage":combined_coverage(ROOT)},
            "production":{"events":public_events,"automaticGate":True,
                          "replay":public_replay},
            "productionPromoted":any(e["event"]=="promote" for e in prod["events"])}

def main():
    p=argparse.ArgumentParser();p.add_argument("--output",required=True,type=Path);a=p.parse_args()
    d=build()
    a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_text(json.dumps(d,ensure_ascii=False,separators=(",",":"),allow_nan=False)+"\n",encoding="utf-8")
    print("Logic Lab dashboard",d["round"],d["completedTasks"],"/",d["totalTasks"],"candidates",d["candidateEvaluations"])

if __name__=="__main__":main()
