#!/usr/bin/env python3
"""Publish verified schedules first, then progressively enrich cards/results."""
from __future__ import annotations
import argparse
import json
import time
from datetime import date, datetime, timedelta
from pathlib import Path
import update_races as legacy
import update_races_v2 as updater
from recover_results import pending_days
from recover_missing_predictions import needs_prediction, recover_day
import raw_racing_data as raw

def discover(target):
    ids, source = legacy.discover_race_ids(target)
    return list(dict.fromkeys(ids)), source

def seed(data, target, ids, source):
    if not ids:
        return 0
    day=legacy.find_day(data,target,create=True)
    existing={r["raceId"] for r in day["races"]}
    ids=[rid for rid in ids if rid not in set(day.get("cancelledRaceIds",[]))]
    for rid in ids:
        if rid not in existing:
            day["races"].append(updater.pending_card(rid,source))
    return len(set(ids)-existing)

def targets(data, mode, explicit, now):
    today=now.date()
    if mode=="prepare":
        return [explicit] if explicit else [today,today+timedelta(days=1)]
    if mode=="result":
        return [explicit or today]
    # Include missing days, not just previously registered days. The 3-day
    # rolling window also catches delayed Actions runs and consecutive holidays.
    recent=[today,today+timedelta(days=1),today-timedelta(days=1),today-timedelta(days=2),today-timedelta(days=3)]
    state=legacy.DATA_PATH.parent/"result_recovery.json"
    attempts=json.loads(state.read_text()).get("attempts",{}) if state.exists() else {}
    older=[date.fromisoformat(d) for d in pending_days(data,today-timedelta(days=1),attempts,predictions=True)]
    return list(dict.fromkeys(recent+older[:3]+([explicit] if explicit else [])))

def run(mode, explicit, phase, state_path, diagnostics):
    data=legacy.load_data()
    now=datetime.now(legacy.JST)
    state={}
    if phase=="seed":
        reports=[]
        changed=0
        for target in targets(data,mode,explicit,now):
            try:
                day=legacy.find_day(data,target,create=False)
                if target<now.date() and day and day.get("races") and all(r.get("result") for r in day["races"]):
                    if any(needs_prediction(r) for r in day["races"]):
                        state[target.isoformat()]={"ids":[r["raceId"] for r in day["races"]],"source":"stored-results"}
                    if day.get("scheduleVerified") or target.isoformat() in state:continue
                try:
                    ids,source=discover(target)
                except Exception:
                    if not day and not target<now.date():raise
                    ids,source=[],"stored-results"
                if target<now.date():
                    records=raw.read_day(target.isoformat())
                    known=[rid for rid,record in records.items() if record.get("sources") and record.get("rows") and all(r.get("race_id")==rid and r.get("date")==target.isoformat() for r in record["rows"].values())]
                    ids=list(dict.fromkeys(ids+known))
                    if known and source=="stored-results":source="verified-raw-calendar"
                # Never erase known races when a later source gives a partial list.
                ids=[rid for rid in dict.fromkeys(ids+[r["raceId"] for r in (day or {}).get("races",[])]) if rid not in set((day or {}).get("cancelledRaceIds",[]))]
                n=seed(data,target,ids,source)
                changed+=n
                if ids and source.startswith("jra-calendar"):
                    current=legacy.find_day(data,target,create=False)
                    if current and not current.get("scheduleVerified"):
                        current["scheduleVerified"]=True
                        changed+=1
                state[target.isoformat()]={"ids":ids,"source":source}
                reports.append({"target":target.isoformat(),"discovered":len(ids),"added":n})
            except Exception as exc:
                reports.append({"target":target.isoformat(),"error":str(exc)})
        if changed:
            legacy.save_data(data)
        Path(state_path).write_text(json.dumps(state,ensure_ascii=False),encoding="utf-8")
        updater.write_diagnostics(diagnostics,{"success":True,"publishBlocked":False,"phase":"seed","changedRaces":changed,"dates":reports})
        print("SCHEDULE CHECKPOINT",reports,flush=True)
        return 0
    if Path(state_path).exists():
        state=json.loads(Path(state_path).read_text(encoding="utf-8"))
    reports=[]
    changed=0
    recovery_path=legacy.DATA_PATH.parent/"result_recovery.json"
    recovery=json.loads(recovery_path.read_text()) if recovery_path.exists() else {}
    attempts=recovery.setdefault("attempts",{})
    attempted_results=False
    # Prefer upcoming cards over past result repairs, then revisit all gaps.
    ordered=sorted(state,key=lambda d:(not updater.before_race_day(date.fromisoformat(d)),d))
    deadline = time.monotonic() + 1200
    for iso in ordered:
        if time.monotonic() >= deadline:
            reports.append({"target":iso,"success":False,"partial":True,"deferred":True,"error":"Enrichment time budget reached"})
            continue
        target=date.fromisoformat(iso)
        info=state[iso]
        day=legacy.find_day(data,target,create=False)
        if not day or not day.get("races"):
            continue
        diag={"target":iso,"races":[]}
        try:
            now=datetime.now(legacy.JST)
            if updater.before_race_day(target) and mode!="result":
                if not any(r.get("predictionDisabledReason")=="情報取得中" or (r.get("predictionDisabledReason")=="新馬戦" and not legacy.horse_frame_map_complete(r.get("horseFrames"),r.get("horseCount"))) for r in day["races"]):
                    continue
                n=updater.prepare_day(data,target,diag,progressive=True,discovery=(info["ids"],info["source"]))
            elif target<now.date() or (target==now.date() and now.hour>=19):
                if all(r.get("result") for r in day["races"]) and not any(needs_prediction(r) for r in day["races"]):
                    continue
                attempted_results=True
                n=0
                if not all(r.get("result") for r in day["races"]):
                    n=updater.result_day(data,target,diag,progressive=True)
                    if n:legacy.save_data(data)
                n+=recover_day(data,day,diag)
                unresolved=[r["raceId"] for r in day["races"] if needs_prediction(r)]
                if unresolved:
                    diag["missingRaceIds"]=unresolved
                    diag["partial"]=True
            else:
                continue
            if n:
                legacy.save_data(data)
                changed+=n
            diag["success"]=True
        except Exception as exc:
            diag.update(success=False,error=str(exc))
            data=legacy.load_data()
        if target<now.date() or (target==now.date() and now.hour>=19):
            attempted_results=True
            attempts[iso]={"lastAttempt":datetime.now(legacy.JST).isoformat(timespec="seconds"),"success":diag.get("success",False) and not diag.get("partial"),"unresolvedRaceIds":diag.get("unresolvedRaceIds",[]),"error":diag.get("error","")}
        reports.append(diag)
    if attempted_results:
        cutoff=datetime.now(legacy.JST).date()
        recovery.update(pendingDates=pending_days(data,cutoff,attempts,predictions=True),cutoff=cutoff.isoformat())
        recovery_path.write_text(json.dumps(recovery,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    updater.write_diagnostics(diagnostics,{"success":True,"publishBlocked":False,"phase":"enrich","changedRaces":changed,
            "partial":any(r.get("partial") or not r.get("success") for r in reports),"dates":reports})
    print("PROGRESSIVE UPDATE",[(r["target"],r.get("success"),len(r.get("missingRaceIds",[])),len(r.get("unresolvedRaceIds",[]))) for r in reports],flush=True)
    return 0

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--mode",choices=["prepare","result","recovery"],required=True)
    p.add_argument("--date")
    p.add_argument("--phase",choices=["seed","enrich"],required=True)
    p.add_argument("--state",required=True)
    p.add_argument("--diagnostics",required=True)
    a=p.parse_args()
    return run(a.mode,date.fromisoformat(a.date) if a.date else None,a.phase,a.state,a.diagnostics)

if __name__=="__main__":
    raise SystemExit(main())
