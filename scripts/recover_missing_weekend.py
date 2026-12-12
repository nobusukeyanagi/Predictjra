#!/usr/bin/env python3
"""Recover the verified 2026-12-12/13 weekend without fabricating past live picks."""
from __future__ import annotations
import argparse
from datetime import date, datetime
import update_races as legacy
import update_races_v2 as updater
from jra_live_fallback import fetch_official, page_meta, card_rows, official_entries

# Explicit official program: https://www.jra.go.jp/keiba/calendar2026/2026/12/1213.html
# and https://jra.jp/keiba/calendar2026/2026/12/1212.html, each lists all 12
# races at the three meetings. These IDs are not guessed for arbitrary dates.
WEEKEND = {
    date(2026,12,12): ("2026060503","2026070403","2026090503"),
    date(2026,12,13): ("2026060504","2026070404","2026090504"),
}
def expected(target):
    return [p+f"{n:02d}" for p in WEEKEND[target] for n in range(1,13)]

def recover_facts(data,target):
    if target >= datetime.now(legacy.JST).date():
        raise ValueError("only a completed past date is eligible")
    ids=expected(target)
    day=legacy.find_day(data,target,create=False)
    existing={r["raceId"]:r for r in (day or {}).get("races",[])}
    staged=dict(existing)
    failures={}
    for rid in ids:
        if rid in staged:
            r=staged[rid]
            try:
                legacy.validate_result_payload(r.get("result"),rid)
                continue
            except ValueError:
                if r.get("prediction"):
                    # Preserve any actual pre-race picks; normal recovery settles them.
                    failures[rid]="existing published prediction requires normal settlement"
                    continue
        try:
            result,source=legacy.fetch_result(rid,target)
            legacy.validate_result_payload(result,rid)
            # Get authoritative runner identity and class independently of payouts.
            try:
                html,card_source=fetch_official(rid,target,legacy.request_html,result=True)
                soup,name,_,_=page_meta(html,rid,target)
                rows=card_rows(soup,result=True)
                entries=[{"horse":r["horse"],"name":r["name"]} for r in rows]
            except Exception:
                html,card_source=fetch_official(rid,target,legacy.request_html)
                _,name,_,_=page_meta(html,rid,target)
                entries=official_entries(html,rid,target)
            entries,_=legacy.normalize_entry_frames(entries)
            field=len(entries)
            if any(int(n)>field for group in result["places"] for n in group):
                raise ValueError("official outcome outside verified roster")
            venue,no=legacy.race_meta(rid)
            staged[rid]={
                "raceId":rid,"venue":venue,"raceNo":no,"raceName":name,
                "horseCount":field,"horseFrames":legacy.jra_frame_map(field),
                "horseNames":{str(e["horse"]):e["name"] for e in entries},
                "prediction":None,"danger":[],"predictionDisabled":True,
                "predictionDisabledReason":"新馬戦" if "新馬" in name else "事前予想未公開",
                "status":"result-only","stake":0,"winStake":0,"winReturn":0,"winMain":None,"payout":0,
                "result":result,"trifectaPayouts":[t["payout"] for t in result["trifectas"]],
                "dataSources":{"discovery":"verified JRA daily program","entries":card_source,"result":source},
            }
            print("RECOVERED FACTS",rid,source,flush=True)
        except Exception as exc:
            failures[rid]=str(exc)
            print("RECOVERY GAP",rid,str(exc),flush=True)
    missing=set(ids)-set(staged)
    # Do not present an incomplete day as complete in historical research.
    if failures or missing:
        return {"date":target.isoformat(),"success":False,"resolved":len(ids)-len(set(failures)|missing),
                "expected":len(ids),"missing":sorted(set(failures)|missing),"errors":failures}
    day=legacy.find_day(data,target,create=True)
    day["races"]=list(staged.values())
    legacy.save_data(data)
    return {"date":target.isoformat(),"success":True,"resolved":len(ids),"expected":len(ids)}

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--diagnostics",required=True)
    args=parser.parse_args()
    data=legacy.load_data()
    now=datetime.now(legacy.JST)
    today=now.date()
    reports=[]
    target=date(2026,12,13)
    # Never create a live prediction for a completed or possibly started day.
    if today<target or (today==target and now.hour<9):
        diag={"races":[],"target":target.isoformat(),"mode":"prepare"}
        old=legacy.discover_race_ids
        try:
            legacy.discover_race_ids=lambda d:(expected(d),"verified JRA daily program") if d in WEEKEND else old(d)
            count=updater.prepare_day(data,target,diag)
            if datetime.now(legacy.JST).date()==target and datetime.now(legacy.JST).hour>=9:
                raise ValueError("pre-race publication deadline exceeded")
            legacy.save_data(data)
            diag.update(success=True,changedRaces=count)
        except Exception as exc:
            diag.update(success=False,fatalError=str(exc))
            data=legacy.load_data()
        finally:
            legacy.discover_race_ids=old
        reports.append(diag)
    for target in WEEKEND:
        if target>=today:
            continue
        try:
            reports.append(recover_facts(data,target))
        except Exception as exc:
            reports.append({"date":target.isoformat(),"success":False,"error":str(exc)})
            data=legacy.load_data()
    success=any(x.get("success") for x in reports)
    updater.write_diagnostics(args.diagnostics,{"mode":"recovery","success":success,"publishBlocked":not success,"dates":reports})
    print("WEEKEND RECOVERY",[(x.get("date") or x.get("target"),x.get("success"),x.get("resolved"),x.get("fatalError")) for x in reports],flush=True)
    return 0 if success else 1

if __name__=="__main__":
    raise SystemExit(main())
