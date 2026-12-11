"""Collect one historical year incrementally; activate only a full verified year.
Checkpoints are kept apart from live predictions and normal raw repair.
"""
import argparse, json, subprocess, sys, tempfile, time, gzip, io
from datetime import date,timedelta,datetime,timezone
from pathlib import Path
import research_period as period
from core.policy import RETRY_INTERVAL

ROOT=period.ROOT
BASE=ROOT/period.REL
def save(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data,ensure_ascii=False,separators=(",",":"),allow_nan=False)+"\n",encoding="utf-8")
    tmp.replace(path)

def all_dates(year):
    first=date(year,1,1)
    return [first+timedelta(days=i) for i in range((date(year+1,1,1)-first).days)]

def validate_calendar(calendar,year):
    assert set(calendar)=={d.isoformat() for d in all_dates(year)}
    ids=[rid for rs in calendar.values() for rid in rs]
    if len(ids)!=len(set(ids)) or len(ids)!=period.COUNTS[year]:
        raise ValueError(f"{year}: annual race coverage {len(set(ids))}/{period.COUNTS[year]}; verify enumeration")
    if not all(rid.startswith(str(year)) for rid in ids):raise ValueError("wrong-year race ID")
    return len(ids)

def acquire(year,minutes=20,max_web=100):
    import build_history_cache as facts
    folder=BASE/str(year)
    calendar_path=folder/"calendar.json"
    calendar=period.load(calendar_path,{})
    errors=period.load(folder/"errors.json",{})
    end=time.monotonic()+minutes*60
    now=datetime.now(timezone.utc)
    def due(key):
        try:return datetime.fromisoformat(errors[key]["at"])+RETRY_INTERVAL<=now
        except (KeyError,ValueError,TypeError):return True
    def fail(key,exc):
        errors[key]={"at":datetime.now(timezone.utc).isoformat(),"error":str(exc)[:600]}
        save(folder/"errors.json",errors)
    def success(key):
        if key in errors:errors.pop(key);save(folder/"errors.json",errors)
    if "calendar-count" in errors:
        if not due("calendar-count"):return False
        calendar={};save(calendar_path,calendar);success("calendar-count")
    budget=max_web
    for day in all_dates(year):
        ds=day.isoformat()
        if ds in calendar or not due(ds):continue
        if budget<=0 or time.monotonic()>=end:return False
        budget-=1
        try:
            ids=facts.discover_db_race_ids(day)
            if any(not x.startswith(str(year)) for x in ids):raise ValueError("wrong year")
            # Cross-check official program on observed race dates where available.
            if ids:
                try:official,_=facts.discover_jra_calendar_race_ids(day)
                except Exception:official=None
                if official and set(official)!=set(ids):
                    raise ValueError("official program and result list disagree")
            calendar[ds]=sorted(set(ids));save(calendar_path,calendar);success(ds)
        except Exception as exc:fail(ds,exc)
    if len(calendar)!=len(all_dates(year)):return False
    try:validate_calendar(calendar,year)
    except ValueError as exc:
        fail("calendar-count",exc)
        print("CALENDAR COVERAGE MISMATCH",exc,flush=True)
        return False
    for ds,ids in sorted(calendar.items()):
        if not ids:continue
        path=folder/"pairs"/(ds+".json")
        pairs=period.load(path,{})
        if set(pairs)-set(ids):
            pairs={rid:pair for rid,pair in pairs.items() if rid in ids};save(path,pairs)
        for rid in ids:
            if rid in pairs or not due(rid):continue
            if budget<=0 or time.monotonic()>=end:return False
            budget-=1
            try:
                result,payout,url=facts.fetch_multisource_full_result(rid,date.fromisoformat(ds))
                if facts.result_date(result,rid)!=ds:raise ValueError("date mismatch")
                facts.synthesize_card_from_result(result,rid)
                facts.validate_result_payout(result,payout,rid)
                pairs[rid]={"result":result.to_csv(index=False),"payout":payout.to_csv(index=False),"source":url}
                save(path,pairs);success(rid)
            except Exception as exc:fail(rid,exc)
    return all(set(period.load(folder/"pairs"/(ds+".json"),{}))==set(ids) for ds,ids in calendar.items() if ids)

def rebuild(year):
    import pandas as pd
    import build_history_cache as facts
    folder=BASE/str(year)
    calendar=period.load(folder/"calendar.json",{})
    count=validate_calendar(calendar,year)
    # Same reconstruction logic as the existing historical archive. Do not
    # overwrite the production model, published data, or original historical cache.
    if (ROOT/"scripts/prediction_logic_candidate.py").read_bytes()!=(ROOT/"scripts/prediction_logic_production.py").read_bytes():
        raise ValueError("candidate/production baseline differs; extension requires validated matching baseline")
    with tempfile.TemporaryDirectory() as td:
        temp=Path(td);source=temp/"source"
        def csv(path,frame):
            path.parent.mkdir(parents=True,exist_ok=True);frame.to_csv(path,index=False,encoding="utf-8-sig")
        for ds,ids in sorted(calendar.items()):
            if not ids:continue
            pairs=period.load(folder/"pairs"/(ds+".json"),{})
            assert set(pairs)==set(ids)
            for rid in ids:
                pair=pairs[rid]
                result=pd.read_csv(io.StringIO(pair["result"]),dtype=str)
                payout=pd.read_csv(io.StringIO(pair["payout"]),dtype=str)
                assert facts.result_date(result,rid)==ds
                card=facts.synthesize_card_from_result(result,rid)
                facts.validate_result_payout(result,payout,rid)
                csv(source/"data/race_results"/str(year)/(rid+".csv"),result)
                csv(source/"data/race_payouts"/(rid+".csv"),payout)
                csv(source/"data/race_cards"/ds.replace("-","")/(rid+".csv"),card)
                csv(source/"data/predictions"/ds.replace("-","")/(rid+".csv"),facts.synthesize_runner_snapshot(card,rid))
        # Reconstruct independently using earlier dates in the collected year.
        # Missing pre-year history is a cold start.
        data=temp/"races.json";save(data,{"days":[]})
        cmd=[sys.executable,str(ROOT/"scripts/rebuild_history.py"),"--source-root",str(source),
             "--source-commit",subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip(),
             "--scope","range","--start-date",f"{year}-01-01","--end-date",f"{year}-12-31","--data-path",str(data)]
        for flag,name in (("audit","audit.json"),("pop-model","pop.json"),("pop-model-bin","pop.joblib"),("market-history","market.json"),("time-baseline","time.json"),("diagnostic","diagnostic.json")):
            cmd.extend(["--"+flag+"-path",str(temp/name)])
        subprocess.run(cmd,cwd=ROOT,check=True)
        built=period.load(data,{})["days"]
        actual={d["date"]:sorted(r["raceId"] for r in d["races"]) for d in built}
        expected={ds:sorted(ids) for ds,ids in calendar.items() if ids}
        if actual!=expected or len(built)!=len(expected):raise ValueError("rebuilt calendar mismatch")
        if not all(r.get("result") and r.get("status") in ("hit","miss","result-only") for d in built for r in d["races"]):
            raise ValueError("incomplete reconstructed result")
        files=[]
        for month in sorted({d["date"][:7] for d in built}):
            path=folder/"years"/(month+".json")
            save(path,{"days":[d for d in built if d["date"].startswith(month)]})
            if path.stat().st_size>=90*1024*1024:raise ValueError("monthly file too large")
            files.append(str(path.relative_to(ROOT)))
        index=period.registry()
        if period.next_year(period.load(ROOT/period.PRODUCTION,{"events":[]}),index)!=year:
            raise ValueError("extension year no longer eligible")
        index["years"][str(year)]={"raceCount":count,"files":files,"verifiedAt":datetime.now(timezone.utc).isoformat()}
        save(ROOT/period.INDEX,index)
        print("VERIFIED YEAR",year,count,flush=True)

def main():
    p=argparse.ArgumentParser();p.add_argument("--year",type=int,required=True);p.add_argument("--minutes",type=int,default=20);p.add_argument("--max-web",type=int,default=100);a=p.parse_args()
    if period.target()!=a.year:return
    if acquire(a.year,a.minutes,a.max_web):rebuild(a.year)
if __name__=="__main__":main()
