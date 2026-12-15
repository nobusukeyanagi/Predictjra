"""Collect fixed-period facts concurrently, then activate both verified years atomically.
Only the coordinator activates the period; workers own disjoint checkpoint files.
"""
import argparse, json, subprocess, sys, tempfile, time, gzip, io, tarfile, re, hashlib, multiprocessing
from concurrent.futures import ProcessPoolExecutor, as_completed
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

def prepare_local_archive(destination):
    """Extract only historical CSV facts from the verified local archive.
    No network access and no modification of the source archive.
    """
    cache=ROOT/"data/history_cache"
    manifest=period.load(cache/"manifest.json",{})
    archive=manifest.get("archive") or {}
    names=[archive["path"]] if archive.get("path") else archive.get("parts",[])
    if not names or not archive.get("sha256"):return None
    sources=[cache/name for name in names]
    if not all(p.is_file() and p.resolve().is_relative_to(cache.resolve()) for p in sources):return None
    destination=Path(destination)
    destination.mkdir(parents=True,exist_ok=True)
    combined=destination/"source.tar.gz"
    digest=hashlib.sha256()
    with combined.open("wb") as dst:
        for source in sources:
            with source.open("rb") as src:
                for chunk in iter(lambda:src.read(1024*1024),b""):
                    digest.update(chunk);dst.write(chunk)
    if digest.hexdigest()!=archive["sha256"]:
        print("LOCAL ARCHIVE hash mismatch; using independent sources",flush=True)
        return None
    count=0
    with tarfile.open(combined,"r:gz") as tf:
        for member in tf:
            if not member.isfile():continue
            path=member.name.removeprefix("./")
            match=re.fullmatch(r"data/race_results/(20[0-9]{2})/(20[0-9]{10})\.csv",path)
            payout=re.fullmatch(r"data/race_payouts/(20[0-9]{10})\.csv",path)
            if match:
                if match[1]!=match[2][:4] or int(match[1])>2021:continue
            elif payout:
                if int(payout[1][:4])>2021:continue
            else:continue
            if member.size>5*1024*1024:continue
            source=tf.extractfile(member)
            if source is None:continue
            target=destination/path
            target.parent.mkdir(parents=True,exist_ok=True)
            target.write_bytes(source.read());count+=1
    print("LOCAL ARCHIVE historical CSV files",count,flush=True)
    return destination

def cached_pair(archive,rid,ds,require_complete=False):
    """Reuse a result/payout pair only if the original validation still passes."""
    if archive is None:return None
    result_path=Path(archive)/"data/race_results"/rid[:4]/(rid+".csv")
    payout_path=Path(archive)/"data/race_payouts"/(rid+".csv")
    if not result_path.is_file() or not payout_path.is_file():return None
    import build_history_cache as facts
    import raw_racing_data as raw
    import pandas as pd
    try:
        result=pd.read_csv(result_path,dtype=str).fillna("")
        payout=pd.read_csv(payout_path,dtype=str).fillna("")
        if facts.result_date(result,rid)!=ds:return None
        facts.synthesize_card_from_result(result,rid)
        facts.validate_result_payout(result,payout,rid)
        rows=raw.normalize(result.to_dict("records"))
        raw.validate(rows,{"raceId":rid},ds)
        if require_complete and raw.missing(rows,{"raceId":rid,"horseCount":len(rows)}):return None
        return result,payout,"verified-local-history-archive"
    except Exception as exc:
        print("LOCAL PAIR REJECTED",rid,str(exc)[:160],flush=True)
        return None

def acquisition_finished(status,year):
    """Acquisition aims at full coverage; activation retains its separate 98% gate."""
    return status["acquired"]==status["complete"]==period.COUNTS[year]

def acquire(year,minutes=20,max_web=100,archive=None):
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
    if acquisition_finished(status,year):return True
    # Independent official source; no need to wait for the old source's retry window.
    if any(kind=="partial" for _,_,kind in gaps):
        try:
            from probe_jra_extension_reports import probe
            probe(year,160,apply=True,deadline=min(end,time.monotonic()+8*60))
            status,gaps=acquisition_status(year)
        except Exception as exc:
            print("OFFICIAL BACKFILL",year,repr(exc),flush=True)
            status,gaps=acquisition_status(year)
    if acquisition_finished(status,year):return True
    budget=max_web
    for ds,rid,kind in sorted(gaps,key=lambda x:(x[2]=="partial",x[0],x[1])):
        if budget<=0 or time.monotonic()>=end:break
        # A newly verified official post-settlement case warrants one immediate
        # recheck of a previous validation mismatch, not an access-limit retry.
        error=errors.get(rid,{}).get("error","")
        sports_error=error.split(" | netkeiba:",1)[0]
        verified_case=(rid in facts.POST_SETTLEMENT_DISQUALIFICATIONS and
                       "SportsNavi:" in sports_error and
                       "win payout horses disagree with official winners" in sports_error and
                       "403" not in sports_error and "429" not in sports_error)
        due_now=due(rid)
        if not due_now and not verified_case:continue
        path=folder/"pairs"/(ds+".json")
        pairs=period.load(path,{})
        try:
            cached=cached_pair(archive,rid,ds,require_complete=True) if kind!="partial" else None
            if cached is not None:
                result,payout,url=cached
                success(rid)
            elif kind=="partial":
                budget-=1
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
                # A source can omit an entire column. Persist verified additions
                # rather than silently losing them on every retry.
                for k in raw.FIELDS:
                    if k not in result.columns:result[k]=""
                for i,row in result.iterrows():
                    nr=rec["rows"][str(int(row["horse_number"]))]
                    for k,v in nr.items():
                        if k in result.columns and not raw.clean(row[k]) and v:result.at[i,k]=v
                payout=pd.read_csv(io.StringIO(original["payout"]),dtype=str)
                url=original["source"]
                if raw.missing(rec["rows"],race):fail(rid,"partial fields remain")
                else:success(rid)
            else:
                budget-=1
                # The previous SportsNavi response was readable; only its old
                # validator failed. Do not revisit a blocked secondary source early.
                fetch=facts.fetch_sportsnavi_result if verified_case and not due_now else facts.fetch_multisource_full_result
                result,payout,url=fetch(rid,date.fromisoformat(ds))
                success(rid)
            if facts.result_date(result,rid)!=ds:raise ValueError("date mismatch")
            facts.synthesize_card_from_result(result,rid)
            facts.validate_result_payout(result,payout,rid)
            pairs[rid]={**pairs.get(rid,{}),"result":result.to_csv(index=False),"payout":payout.to_csv(index=False),"source":url}
            save(path,pairs)
        except Exception as exc:fail(rid,exc)
    status,_=acquisition_status(year)
    print("EXTENSION COVERAGE",year,status,flush=True)
    return status["acquired"]==period.COUNTS[year] and status["rate"]>=period.COVERAGE_THRESHOLD

def prior_horses():
    import raw_racing_data as raw
    horses={}
    for path in sorted((BASE/"2020"/"pairs").glob("*.json")):
        for pair in period.load(path,{}).values():
            for row in raw.csv_rows(pair["result"]).values():
                h=row.get("horse_id","")
                if h:horses[h]=row.get("horse_name","")
    return horses

def prior_expected(horses,checked):
    expected={}
    for hid,links in checked.items():
        if hid not in horses:continue
        for rid,ds in links.items():
            if rid in expected and expected[rid]!=ds:raise ValueError("prior race date conflict")
            expected[rid]=ds
    return expected

def prior_errors(folder,kind):
    path=folder/(kind+"_errors.json")
    if path.exists():return period.load(path,{})
    old=period.load(folder/"errors.json",{})
    length=10 if kind=="horse" else 12
    return {k:v for k,v in old.items() if len(k)==length}

def retry_due(errors,key):
    try:return datetime.fromisoformat(errors[key]["at"])+RETRY_INTERVAL<=datetime.now(timezone.utc)
    except (KeyError,ValueError,TypeError):return True

def horse_retry_due(errors,hid,now=None):
    """Retry transient SportsNavi 500s after four hours, never shorten access-limit backoff."""
    now=now or datetime.now(timezone.utc)
    item=errors.get(hid,{})
    message=item.get("error","")
    interval=RETRY_INTERVAL
    if ("sports.yahoo.co.jp/keiba/directory/horse/"+hid+"/" in message
            and "500 Server Error" in message and not re.search(r"\b(?:403|429)\b",message)):
        interval=timedelta(hours=4)
    try:return datetime.fromisoformat(item["at"])+interval<=now
    except (KeyError,ValueError,TypeError):return True

def record_error(path,errors,key,exc):
    errors[key]={"at":datetime.now(timezone.utc).isoformat(),"error":str(exc)[:500]}
    save(path,errors)

def mark_young_horses(horses,checked):
    for hid in horses:
        if hid not in checked and len(hid)==10 and hid[:4].isdigit() and int(hid[:4])>=2018:
            checked[hid]={}
    return checked

def discover_prior_horses(minutes=20,max_web=300):
    import build_history_cache as facts
    import research_extension_sources as sources
    folder=BASE/"prior"
    end=time.monotonic()+minutes*60
    horses=prior_horses()
    checked=period.load(folder/"horses.json",{})
    error_path=folder/"horse_errors.json"
    errors=prior_errors(folder,"horse")
    # Mark provably ineligible young horses immediately, independent of web budget.
    mark_young_horses(horses,checked)
    save(folder/"horses.json",checked)
    budget=max_web
    for hid in sorted(horses):
        if hid in checked:continue
        if budget<=0 or time.monotonic()>=end:break
        if not horse_retry_due(errors,hid):continue
        budget-=1
        try:
            url=sources.SPORT+"/directory/horse/"+hid+"/"
            html=facts._request_web(url,pause=.05,attempts=2)
            checked[hid]=sources.horse_prior_links(html,hid)
            errors.pop(hid,None)
            save(folder/"horses.json",checked)
        except Exception as exc:record_error(error_path,errors,hid,exc)
    save(error_path,errors)
    print("PRIOR HORSES",len(set(checked)&set(horses)),len(horses),flush=True)

# Split by complete race day so workers never modify the same pair file.
PRIOR_RESULT_SHARDS=2

def prior_result_shard(ds):
    return date.fromisoformat(ds).toordinal()%PRIOR_RESULT_SHARDS

def prior_race_error_path(folder,shard):
    return folder/f"race_errors_shard_{shard}.json"

def prepare_prior_result_shards(folder,expected):
    """One-time migration of retry records, before starting any writer."""
    previous=prior_errors(folder,"race")
    for shard in range(PRIOR_RESULT_SHARDS):
        path=prior_race_error_path(folder,shard)
        if not path.exists():
            save(path,{rid:err for rid,err in previous.items()
                       if rid in expected and prior_result_shard(expected[rid])==shard})

def merge_prior_result_errors(folder):
    """Only the coordinator writes the combined diagnostic file."""
    errors={}
    for shard in range(PRIOR_RESULT_SHARDS):
        part=period.load(prior_race_error_path(folder,shard),{})
        if set(errors)&set(part):raise ValueError("overlapping prior race error shards")
        errors.update(part)
    save(folder/"race_errors.json",errors)

def acquire_prior_results(minutes=20,max_web=300,archive=None,shard=None):
    import build_history_cache as facts
    import raw_racing_data as raw
    folder=BASE/"prior"
    end=time.monotonic()+minutes*60
    horses=prior_horses()
    checked=period.load(folder/"horses.json",{})
    expected=prior_expected(horses,checked)
    if shard is None:
        error_path=folder/"race_errors.json"
        errors=prior_errors(folder,"race")
    else:
        error_path=prior_race_error_path(folder,shard)
        errors=period.load(error_path,{})
        expected={rid:ds for rid,ds in expected.items() if prior_result_shard(ds)==shard}
    budget=max_web
    day_cache={}
    for rid,ds in sorted(expected.items(),key=lambda kv:(kv[1],kv[0])):
        if ds not in day_cache:
            day_cache[ds]=period.load(folder/"pairs"/(ds+".json"),{})
        pairs=day_cache[ds]
        if rid in pairs:continue
        if time.monotonic()>=end:break
        error=errors.get(rid,{}).get("error","")
        sports_error=error.split(" | netkeiba:",1)[0]
        verified_case=(rid in facts.POST_SETTLEMENT_DISQUALIFICATIONS and
                       "SportsNavi:" in sports_error and
                       "win payout horses disagree with official winners" in sports_error and
                       "403" not in sports_error and "429" not in sports_error)
        due_now=retry_due(errors,rid)
        if not due_now and not verified_case:continue
        try:
            cached=cached_pair(archive,rid,ds)
            if cached is not None:result,payout,url=cached
            else:
                if budget<=0:continue
                budget-=1
                fetch=facts.fetch_sportsnavi_result if verified_case and not due_now else facts.fetch_multisource_full_result
                result,payout,url=fetch(rid,date.fromisoformat(ds))
            if facts.result_date(result,rid)!=ds:raise ValueError("prior date mismatch")
            facts.validate_result_payout(result,payout,rid)
            rows=raw.normalize(result.to_dict("records"))
            if not any(r.get("horse_id") in horses for r in rows.values()):raise ValueError("prior race not linked to a 2020 runner")
            pairs[rid]={"result":result.to_csv(index=False),"payout":payout.to_csv(index=False),"source":url}
            save(folder/"pairs"/(ds+".json"),pairs)
            if rid in errors:
                errors.pop(rid,None)
                save(error_path,errors)
        except Exception as exc:record_error(error_path,errors,rid,exc)
    save(error_path,errors)
    print("PRIOR RESULTS",sum(len(v) for v in day_cache.values()),"checked targets",len(expected),"shard",shard,flush=True)

def prior_status():
    """The coordinator calculates coverage from the latest atomic checkpoints."""
    folder=BASE/"prior"
    horses=prior_horses()
    checked=period.load(folder/"horses.json",{})
    expected=prior_expected(horses,checked)
    acquired=0
    day_cache={}
    for rid,ds in expected.items():
        if ds not in day_cache:day_cache[ds]=period.load(folder/"pairs"/(ds+".json"),{})
        acquired+=rid in day_cache[ds]
    checked_count=len(set(checked)&set(horses))
    status={"horses":len(horses),"checked":checked_count,"expectedRaces":len(expected),"acquiredRaces":acquired,
            "files":[str(p.relative_to(ROOT)) for p in sorted((folder/"pairs").glob("*.json"))]}
    save(folder/"coverage.json",status)
    print("PRIOR HISTORY",{k:v for k,v in status.items() if k!="files"},flush=True)
    return bool(horses) and checked_count>=period.COVERAGE_THRESHOLD*len(horses) and acquired>=period.COVERAGE_THRESHOLD*len(expected)

def prior_history(minutes=20,max_web=300):
    discover_prior_horses(minutes,max_web)
    folder=BASE/"prior"
    expected=prior_expected(prior_horses(),period.load(folder/"horses.json",{}))
    prepare_prior_result_shards(folder,expected)
    for shard in range(PRIOR_RESULT_SHARDS):
        acquire_prior_results(minutes,max_web//PRIOR_RESULT_SHARDS+(shard<max_web%PRIOR_RESULT_SHARDS),shard=shard)
    merge_prior_result_errors(folder)
    return prior_status()

def collect_parallel(years,minutes,max_web,archive=None):
    """Use separate processes, HTTP sessions and error checkpoints; one writer per shard."""
    tasks={}
    failed=[]
    folder=BASE/"prior"
    horses=prior_horses()
    expected=prior_expected(horses,period.load(folder/"horses.json",{}))
    prepare_prior_result_shards(folder,expected)
    # Keep the same total request budget, per-source retry interval and
    # validation. Two disjoint result workers make use of idle year workers.
    with ProcessPoolExecutor(max_workers=3+PRIOR_RESULT_SHARDS,mp_context=multiprocessing.get_context("spawn")) as pool:
        for year in years:tasks[pool.submit(acquire,year,minutes,max_web,archive)]=str(year)
        tasks[pool.submit(discover_prior_horses,minutes,max_web)]="prior-horses"
        for shard in range(PRIOR_RESULT_SHARDS):
            budget=max_web//PRIOR_RESULT_SHARDS+(shard<max_web%PRIOR_RESULT_SHARDS)
            tasks[pool.submit(acquire_prior_results,minutes,budget,archive,shard)]=f"prior-results-{shard}"
        for future in as_completed(tasks):
            label=tasks[future]
            try:
                future.result()
                print("EXTENSION WORKER DONE",label,flush=True)
            except Exception as exc:
                print("EXTENSION WORKER FAILED",label,repr(exc),flush=True)
                failed.append(label)
    merge_prior_result_errors(folder)
    return failed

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

def extension_gate():
    prior_ready=prior_status()
    ready={}
    for year in period.EXTENSION_YEARS:
        status,_=acquisition_status(year)
        try:
            validate_calendar(period.load(BASE/str(year)/"calendar.json",{}),year)
            calendar_ready=True
        except (AssertionError,ValueError):
            calendar_ready=False
        ready[year]=calendar_ready and status["acquired"]==period.COUNTS[year] and status["rate"]>=period.COVERAGE_THRESHOLD
    return all(ready.values()) and prior_ready

def preflight_settlements():
    """Check real, previously verified exceptional races before expensive rebuilding."""
    import pandas as pd
    from core.post_settlement import POST_SETTLEMENT_DISQUALIFICATIONS, verified_settled_result
    from rebuild_history import build_result_from_frames
    for rid,evidence in POST_SETTLEMENT_DISQUALIFICATIONS.items():
        folder=BASE/(rid[:4] if int(rid[:4]) in period.EXTENSION_YEARS else "prior")
        pair=period.load(folder/"pairs"/(evidence["date"]+".json"),{}).get(rid)
        if pair is None:
            if int(rid[:4]) in period.EXTENSION_YEARS:
                raise ValueError(f"{rid}: required settlement preflight pair missing")
            continue
        result=pd.read_csv(io.StringIO(pair["result"]),dtype=str)
        payout=pd.read_csv(io.StringIO(pair["payout"]),dtype=str)
        built,_=build_result_from_frames(rid,result,payout)
        if not verified_settled_result(rid,built):raise ValueError(f"{rid}: settlement preflight mismatch")
        print("SETTLEMENT PREFLIGHT PASS",rid,flush=True)

def file_digest(paths):
    digest=hashlib.sha256()
    for path in sorted(set(paths)):
        digest.update(str(path.relative_to(ROOT)).encode()+b"\0")
        with path.open("rb") as source:
            for block in iter(lambda:source.read(1024*1024),b""):digest.update(block)
        digest.update(b"\0")
    return digest.hexdigest()

def rebuild_inputs(year):
    # Include actual facts and local reconstruction dependencies, not unrelated
    # UI or research changes. The second year also depends on first-year facts.
    import ast
    scripts=ROOT/"scripts"
    pending=[scripts/name for name in ("research_extension.py","rebuild_history.py","build_history_cache.py",
                "prediction_logic_candidate.py","prediction_logic_production.py","raw_racing_data.py","race_grade_backfill.py")]
    code=set()
    while pending:
        path=pending.pop()
        if path in code or not path.is_file():continue
        code.add(path)
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8-sig"))):
            names=[alias.name for alias in node.names] if isinstance(node,ast.Import) else [node.module] if isinstance(node,ast.ImportFrom) and node.module else []
            for name in names:
                rel=Path(*name.split("."))
                bases=[scripts]
                if isinstance(node,ast.ImportFrom) and node.level:
                    bases.append(path.parent)
                for base in bases:
                    pending.extend((base/rel.with_suffix(".py"),base/rel/"__init__.py"))
    paths=list(code)+[ROOT/"requirements.txt",BASE/str(year)/"calendar.json",BASE/str(year)/"classes.json"]
    paths.extend((BASE/str(year)/"pairs").glob("*.json"))
    paths.extend((BASE/"prior"/"pairs").glob("*.json"))
    if year==2021:paths.extend((BASE/"2020"/"pairs").glob("*.json"))
    return file_digest(paths)

def checkpoint_valid(index,year,input_digest):
    item=index.get("years",{}).get(str(year),{})
    if not period.year_ready(index,year) or item.get("inputDigest")!=input_digest:return False
    paths=[ROOT/p for p in item["files"]]
    if not all(p.is_file() and p.parent==BASE/str(year)/"years" for p in paths):return False
    return item.get("outputDigest")==file_digest(paths)

def advance_rebuild():
    """At most one expensive year per run, or atomic activation after both."""
    preflight_settlements()
    index=period.registry()
    for year in period.EXTENSION_YEARS:
        fingerprint=rebuild_inputs(year)
        if checkpoint_valid(index,year,fingerprint):
            print("REUSE VERIFIED YEAR",year,flush=True)
            continue
        rebuild(year)
        index=period.registry()
        item=index["years"][str(year)]
        item["inputDigest"]=fingerprint
        item["outputDigest"]=file_digest([ROOT/p for p in item["files"]])
        save(ROOT/period.INDEX,index)
        print("YEAR CHECKPOINT READY",year,flush=True)
        return
    if not all(period.year_ready(index,y) for y in period.EXTENSION_YEARS):raise ValueError("fixed period incomplete")
    if period.activation_deferred():return
    index.update(fixedStart=period.FIXED_START,activatedAt=datetime.now(timezone.utc).isoformat(),
                 priorHistory=period.load(BASE/"prior"/"coverage.json",{}))
    save(ROOT/period.INDEX,index)
    print("FIXED RESEARCH PERIOD READY",flush=True)

def main():
    p=argparse.ArgumentParser();p.add_argument("--year",type=int,nargs="+",default=list(period.EXTENSION_YEARS));p.add_argument("--minutes",type=int,default=20);p.add_argument("--max-web",type=int,default=100);p.add_argument("--repair-active",action="store_true");a=p.parse_args()
    if a.repair_active:
        if set(period.ready_years())!=set(period.EXTENSION_YEARS):raise ValueError("fixed period not activated")
        # Improve raw source facts only; never overwrite an activated annual
        # reconstruction or silently change the fixed period registry.
        failed=collect_parallel(tuple(period.EXTENSION_YEARS),a.minutes,a.max_web,None)
        prior_status()
        if failed:raise RuntimeError("fixed-period repair failed: "+", ".join(failed))
        return
    if period.ready_years():return
    if any(y not in period.EXTENSION_YEARS for y in a.year):raise ValueError("only fixed extension years are eligible")
    if extension_gate():
        if period.activation_deferred():
            print("FIXED RESEARCH PERIOD READY FOR REBUILD; activation deliberately deferred",flush=True)
            return
        advance_rebuild()
        return
    # Acquisition is independently checkpointed before any expensive rebuild.
    with tempfile.TemporaryDirectory(prefix="extension-local-facts-") as tmp:
        archive=None
        try:archive=prepare_local_archive(tmp)
        except Exception as exc:print("LOCAL ARCHIVE unavailable",repr(exc),flush=True)
        failed=collect_parallel(tuple(dict.fromkeys(a.year)),a.minutes,a.max_web,archive)
    prior_status()
    if failed:raise RuntimeError("extension workers failed: "+", ".join(failed))
if __name__=="__main__":main()
