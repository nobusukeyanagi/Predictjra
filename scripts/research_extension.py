"""Collect one historical year incrementally; activate only a full verified year.
Checkpoints are kept apart from live predictions and normal raw repair.
"""
import argparse, json, subprocess, sys, tempfile, time, gzip, io
from datetime import date,timedelta,datetime,timezone
from pathlib import Path
import research_period as period
from core.policy import RETRY_INTERVAL
from core.json_io import write_json

ROOT=period.ROOT
BASE=ROOT/period.REL
def save(path,data):
    write_json(path,data)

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

def acquisition_status(year):
    import raw_racing_data as raw
    from race_grade_backfill import grade,CODES
    folder=BASE/str(year)
    calendar=period.load(folder/"calendar.json",{})
    classes=period.load(folder/"classes.json",{})
    got=complete=0
    class_ids={rid for rid,code in classes.items() if rid.startswith(str(year)) and len(rid)==12 and rid.isdigit() and code in CODES}
    acquired_ids=set()
    gaps=[]
    for ds,ids in sorted(calendar.items()):
        pairs=period.load(folder/"pairs"/(ds+".json"),{})
        for rid in ids:
            pair=pairs.get(rid)
            if not pair:
                gaps.append((ds,rid,"missing"))
                continue
            got+=1
            acquired_ids.add(rid)
            try:
                rows=raw.csv_rows(pair["result"])
                label=next(iter(rows.values())).get("race_name")
                has_class=rid in class_ids or bool(grade(label))
                if has_class:class_ids.add(rid)
                if not raw.missing(rows,{"raceId":rid,"horseCount":len(rows)}) and has_class:
                    complete+=1
                else:gaps.append((ds,rid,"partial"))
            except Exception:gaps.append((ds,rid,"invalid"))
    status={"expected":period.COUNTS[year],"acquired":got,"complete":complete,
            "calendarRaces":sum(map(len,calendar.values())),"rate":complete/period.COUNTS[year],
            "classKnown":len(class_ids),"publicAcquired":len(acquired_ids|class_ids)}
    previous=period.load(folder/"coverage.json",{})
    status["updatedAt"]=previous.get("updatedAt") if all(previous.get(k)==v for k,v in status.items()) else datetime.now(timezone.utc).isoformat()
    if not status["updatedAt"]:status["updatedAt"]=datetime.now(timezone.utc).isoformat()
    save(folder/"coverage.json",status)
    return status,gaps

def acquire(year,minutes=20,max_web=100):
    import build_history_cache as facts
    import raw_racing_data as raw
    import research_extension_sources as sources
    import pandas as pd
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
    try:validate_calendar(calendar,year)
    except (AssertionError,ValueError):
        # Replace the failing day-by-day netkeiba scan with historical meeting
        # lists. Annual official counts still determine whether enumeration is safe.
        calendar=sources.meeting_calendar(year,folder,end)
        if calendar is None:return False
        save(calendar_path,calendar)
    status,gaps=acquisition_status(year)
    if status["acquired"]==period.COUNTS[year] and status["rate"]>=period.COVERAGE_THRESHOLD:return True
    budget=max_web
    for ds,rid,kind in sorted(gaps,key=lambda x:(x[2]=="partial",x[0],x[1])):
        if budget<=0 or time.monotonic()>=end:break
        if not due(rid):continue
        budget-=1
        path=folder/"pairs"/(ds+".json")
        pairs=period.load(path,{})
        try:
            if kind=="partial":
                original=pairs[rid]
                rows=raw.csv_rows(original["result"])
                rec={"rows":rows,"sources":[original["source"]]}
                race={"raceId":rid,"horseCount":len(rows),"horseNames":{n:v["horse_name"] for n,v in rows.items()}}
                # Try the exact result header first, then the independent source.
                try:raw.fetch_track_condition(rid,ds,rec,race)
                except Exception:pass
                if raw.missing(rec["rows"],race):
                    try:
                        frame,other_payout,url=facts.fetch_netkeiba_result_with_fallback(rid,date.fromisoformat(ds))
                        other=raw.normalize(frame.to_dict("records"))
                        raw.validate(other,race,ds)
                        if set(other)!=set(rows):raise ValueError("alternative roster mismatch")
                        raw.merge(rec,other,url)
                        raw.fill_race_track_condition(rec)
                    except Exception as exc:print("PARTIAL SOURCE",rid,exc,flush=True)
                if rec.get("conflicts"):raise ValueError("conflicting alternative result")
                # Retain original full CSV columns; only add verified missing fields.
                result=pd.read_csv(io.StringIO(original["result"]),dtype=str).fillna("")
                for i,row in result.iterrows():
                    nr=rec["rows"][str(int(row["horse_number"]))]
                    for k,v in nr.items():
                        if k in result.columns and not str(row[k]).strip() and v:result.at[i,k]=v
                payout=pd.read_csv(io.StringIO(original["payout"]),dtype=str)
                url=original["source"]
                if raw.missing(rec["rows"],race):fail(rid,"partial fields remain")
                else:success(rid)
            else:
                result,payout,url=facts.fetch_multisource_full_result(rid,date.fromisoformat(ds))
                success(rid)
            if facts.result_date(result,rid)!=ds:raise ValueError("date mismatch")
            facts.synthesize_card_from_result(result,rid)
            facts.validate_result_payout(result,payout,rid)
            pairs[rid]={"result":result.to_csv(index=False),"payout":payout.to_csv(index=False),"source":url}
            save(path,pairs)
        except Exception as exc:fail(rid,exc)
    status,_=acquisition_status(year)
    print("EXTENSION COVERAGE",year,status,flush=True)
    return status["acquired"]==period.COUNTS[year] and status["rate"]>=period.COVERAGE_THRESHOLD

def prior_history(minutes=20,max_web=300):
    """Use actual horse-career race links, then acquire full fields for each JRA race."""
    import build_history_cache as facts
    import raw_racing_data as raw
    import research_extension_sources as sources
    folder=BASE/"prior"
    end=time.monotonic()+minutes*60
    horses={}
    for path in sorted((BASE/"2020"/"pairs").glob("*.json")):
        for pair in period.load(path,{}).values():
            for row in raw.csv_rows(pair["result"]).values():
                h=row.get("horse_id","")
                if h:horses[h]=row.get("horse_name","")
    checked=period.load(folder/"horses.json",{})
    errors=period.load(folder/"errors.json",{})
    def due(key):
        try:return datetime.fromisoformat(errors[key]["at"])+RETRY_INTERVAL<=datetime.now(timezone.utc)
        except (KeyError,ValueError,TypeError):return True
    def failure(key,exc):
        errors[key]={"at":datetime.now(timezone.utc).isoformat(),"error":str(exc)[:500]}
        save(folder/"errors.json",errors)
    budget=max_web
    for hid in sorted(horses):
        if hid in checked:continue
        # Horses born in 2018 or later could not race in JRA before 2020.
        if len(hid)==10 and hid[:4].isdigit() and int(hid[:4])>=2018:
            checked[hid]={};continue
        if budget<=0 or time.monotonic()>=end:break
        if not due(hid):continue
        budget-=1
        try:
            url=sources.SPORT+"/directory/horse/"+hid+"/"
            html=facts._request_web(url,pause=.05,attempts=2)
            checked[hid]=sources.horse_prior_links(html,hid)
            errors.pop(hid,None)
            save(folder/"horses.json",checked)
        except Exception as exc:failure(hid,exc)
    save(folder/"horses.json",checked)
    expected={}
    for hid,links in checked.items():
        if hid not in horses:continue
        for rid,ds in links.items():
            if rid in expected and expected[rid]!=ds:raise ValueError("prior race date conflict")
            expected[rid]=ds
    acquired=0
    for rid,ds in sorted(expected.items(),key=lambda kv:(kv[1],kv[0])):
        path=folder/"pairs"/(ds+".json")
        pairs=period.load(path,{})
        if rid in pairs:acquired+=1;continue
        if budget<=0 or time.monotonic()>=end or not due(rid):continue
        budget-=1
        try:
            result,payout,url=facts.fetch_multisource_full_result(rid,date.fromisoformat(ds))
            if facts.result_date(result,rid)!=ds:raise ValueError("prior date mismatch")
            facts.validate_result_payout(result,payout,rid)
            rows=raw.normalize(result.to_dict("records"))
            if not any(r.get("horse_id") in horses for r in rows.values()):raise ValueError("prior race not linked to a 2020 runner")
            pairs[rid]={"result":result.to_csv(index=False),"payout":payout.to_csv(index=False),"source":url}
            save(path,pairs);acquired+=1
            errors.pop(rid,None)
        except Exception as exc:failure(rid,exc)
    save(folder/"errors.json",errors)
    checked_count=len(set(checked)&set(horses))
    status={"horses":len(horses),"checked":checked_count,"expectedRaces":len(expected),"acquiredRaces":acquired,
            "files":[str(p.relative_to(ROOT)) for p in sorted((folder/"pairs").glob("*.json"))]}
    save(folder/"coverage.json",status)
    print("PRIOR HISTORY", {k:v for k,v in status.items() if k!="files"},flush=True)
    return bool(horses) and checked_count>=period.COVERAGE_THRESHOLD*len(horses) and acquired>=period.COVERAGE_THRESHOLD*len(expected)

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
        # Warm up both years from all verified earlier JRA race results.
        prior_paths=list((BASE/"prior"/"pairs").glob("*.json"))
        if year==2021:prior_paths.extend((BASE/"2020"/"pairs").glob("*.json"))
        for path in prior_paths:
            for rid,pair in period.load(path,{}).items():
                result=pd.read_csv(io.StringIO(pair["result"]),dtype=str)
                if facts.result_date(result,rid)>=f"{year}-01-01":continue
                csv(source/"data/race_results"/rid[:4]/(rid+".csv"),result)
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
        status,_=acquisition_status(year)
        if status["rate"]<period.COVERAGE_THRESHOLD:raise ValueError("extension coverage below threshold")
        index.setdefault("years",{})[str(year)]={"raceCount":count,"completeRaces":status["complete"],"files":files,"verifiedAt":datetime.now(timezone.utc).isoformat()}
        save(ROOT/period.INDEX,index)
        print("VERIFIED YEAR",year,count,flush=True)

def main():
    p=argparse.ArgumentParser();p.add_argument("--year",type=int,nargs="+",default=list(period.EXTENSION_YEARS));p.add_argument("--minutes",type=int,default=20);p.add_argument("--max-web",type=int,default=100);a=p.parse_args()
    if period.ready_years():return
    ready={}
    for year in a.year:
        if year not in period.EXTENSION_YEARS:raise ValueError("only fixed extension years are eligible")
        try:ready[year]=acquire(year,a.minutes,a.max_web)
        except Exception as exc:print("YEAR ACQUISITION RETRY",year,exc,flush=True);ready[year]=False
    prior_ready=prior_history(a.minutes,a.max_web)
    if all(ready.get(y) for y in period.EXTENSION_YEARS) and prior_ready:
        for year in period.EXTENSION_YEARS:rebuild(year)
        index=period.registry()
        if not all(period.year_ready(index,y) for y in period.EXTENSION_YEARS):raise ValueError("fixed period incomplete")
        index.update(fixedStart=period.FIXED_START,activatedAt=datetime.now(timezone.utc).isoformat(),
                     priorHistory=period.load(BASE/"prior"/"coverage.json",{}))
        save(ROOT/period.INDEX,index)
        print("FIXED RESEARCH PERIOD READY",flush=True)
if __name__=="__main__":main()
