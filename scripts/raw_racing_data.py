#!/usr/bin/env python3
"""Independent raw JRA facts collection. Never alters published predictions.
Reuse validated archives, reconcile fields, retry unresolved races across sites.
Store deterministic daily gzip checkpoints and explicit coverage, not fabricated data.
"""
from __future__ import annotations
import argparse,csv,gzip,hashlib,io,json,math,re,tarfile,time,unicodedata
from collections import Counter,defaultdict
from datetime import date,datetime,timezone,timedelta
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import urlopen
from core.http_io import fetch_html
from core.schema_versions import RAW_RACING_VERSION, RAW_ARCHIVE_SCAN_VERSION
import build_history_cache as facts
from raw_acquisition_gate import source_revision
from core.policy import BASE_RESEARCH_START, RETRY_INTERVAL
from core.json_io import read_json, write_json, atomic_write_bytes
from core.race_data_coverage import REQUIRED, PERFORMANCE, FIELDS, integer, missing, clean, name, normalize, csv_rows, expected_days as coverage_expected_days

ROOT=Path(__file__).resolve().parents[1]
CACHE=ROOT/"data/history_cache"
STORE=CACHE/"raw_racing"
VERSION=RAW_RACING_VERSION
ARCHIVE_SCAN_VERSION=RAW_ARCHIVE_SCAN_VERSION
def now():return datetime.now(timezone.utc).isoformat()
def load(p,default=None):
    return read_json(p,default)
def write(p,d):
    write_json(p,d,sort_keys=True)
def shard(day):return STORE/"days"/day[:4]/(day+".json.gz")
def read_day(day):
    p=shard(day)
    return json.loads(gzip.decompress(p.read_bytes())) if p.exists() else {}
def save_day(day,records):
    p=shard(day);p.parent.mkdir(parents=True,exist_ok=True)
    data=gzip.compress(json.dumps(records,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode(),mtime=0)
    if p.exists() and p.read_bytes()==data:return
    atomic_write_bytes(p,data)
def expected_days():return coverage_expected_days(ROOT)
def validate(rows,race,day):
    rid=race["raceId"]
    if any(r["race_id"]!=rid or r["date"]!=day for r in rows.values()):raise ValueError("race ID/date mismatch")
    roster={str(k):name(v) for k,v in (race.get("horseNames") or {}).items()}
    if not roster:
        roster={str(h["no"]):name(h.get("name")) for h in (race.get("modelMeta") or {}).get("indexDetail",{}).get("horses",[])}
    if roster:
        for n,r in rows.items():
            if n not in roster or (roster[n] and name(r["horse_name"])!=roster[n]):raise ValueError("runner identity mismatch: "+n)
    places=(race.get("result") or {}).get("places",[])
    # Verify all published top-three groups, including ties.
    for i,group in enumerate(places[:3],1):
        if any(str(n) not in rows or integer(rows[str(n)]["finish_position"])!=i for n in group):
            # In dead heats the next official position may be skipped.
            expected_rank=1+sum(len(g) for g in places[:i-1])
            if any(str(n) not in rows or integer(rows[str(n)]["finish_position"])!=expected_rank for n in group):
                raise ValueError("published finish mismatch")
    return rows
def merge(record,rows,source):
    record.setdefault("rows",{});record.setdefault("sources",[])
    if source not in record["sources"]:record["sources"].append(source)
    conflicts=set(record.get("conflicts",[]))
    for n,r in rows.items():
        old=record["rows"].setdefault(n,{})
        if old.get("horse_id") and r.get("horse_id") and old["horse_id"]!=r["horse_id"]:
            conflicts.add(n+":horse_id");continue
        for k,v in r.items():
            if not v:continue
            if not old.get(k):old[k]=v
            elif k in ("time","last_3f","finish_position","horse_id") and old[k]!=v:
                verified=record.get("verifiedFields",{}).get(n+":"+k)
                if verified and verified.get("value")==old[k]:
                    # An official correction remains authoritative. Preserve the
                    # original conflicting value and source in the evidence record.
                    continue
                try:equal=float(old[k])==float(v)
                except ValueError:equal=False
                if not equal:conflicts.add(n+":"+k)
    if conflicts:record["conflicts"]=sorted(conflicts)
def apply_official_correction(record,correction,race_id,day):
    """A narrow, audited correction: never replace an unverified horse or time."""
    n=correction["horseNo"];field=correction["field"];key=n+":"+field
    if correction["raceId"]!=race_id or correction["date"]!=day or field!="last_3f":
        return False
    row=record.get("rows",{}).get(n)
    if not row or row.get("race_id")!=race_id or row.get("date")!=day:
        return False
    if name(row.get("horse_name"))!=name(correction["horseName"]) or clean(row.get("time"))!=correction["time"]:
        return False
    if not re.fullmatch(r"\d{2,3}\.\d",correction["value"]) or not correction["source"].startswith("https://app.jra.jp/JRADB/"):
        return False
    evidence=record.setdefault("verifiedFields",{})
    if key in evidence and evidence[key]["value"]!=correction["value"]:
        raise ValueError("conflicting official correction")
    if key not in evidence:
        evidence[key]={"previous":row.get(field),"value":correction["value"],"source":correction["source"]}
    row[field]=correction["value"]
    remaining=[v for v in record.get("conflicts",[]) if v!=key]
    if remaining:record["conflicts"]=remaining
    else:record.pop("conflicts",None)
    if correction["source"] not in record.setdefault("sources",[]):
        record["sources"].append(correction["source"])
    return True

def apply_verified_stayers_track(record,rid,day,race):
    evidence={
        ("202206050111","2022-12-03"):("https://app.jra.jp/JRADB/accessS.html?CNAME=sw01sde1006202205011120221203%2F12",
           ["ディアスティマ","ユーキャンスマイル","マンオブスピリット","メロディーレーン","シークレットラン","ナムラカミカゼ","シルヴァーソニック","アドマイヤアルバ","ディバインフォース","ベスビアナイト","カウディーリョ","プリュムドール","アイアンバローズ","エドノフェリーチェ"]),
        # JRA official meeting report, physical page 6 (race 11, 33011).
        ("202606050111","2026-12-05"):("https://www.jra.go.jp/datafile/seiseki/report/2026/2026-5nakayama1.pdf#page=6",
           ["ゴールデンスナップ","シルブロン","ミラージュナイト","マイネルカンパーナ","メリオーレム","ヴェルミセル","メイショウブレゲ","チャックネイト","ローシャムパーク","ブレイヴロッカー","コーチェラバレー","パンジャ","ホーエリート","ショウナンラプンタ","コスモブッドレア"]),
    }.get((rid,day))
    if not evidence:return False
    source,roster=evidence
    rows=record.get("rows",{})
    if set(rows)!=set(map(str,range(1,len(roster)+1))):return False
    try:validate(rows,race,day)
    except ValueError:return False
    if any(name(rows[str(n)].get("horse_name"))!=horse or rows[str(n)].get("surface")!="芝" or integer(rows[str(n)].get("distance_m"))!=3600 or clean(rows[str(n)].get("track_condition")) not in ("","良") for n,horse in enumerate(roster,1)):return False
    changed=False
    for n,row in rows.items():
        if not clean(row.get("track_condition")):
            row["track_condition"]="良"
            record.setdefault("verifiedFields",{})[n+":track_condition"]={"value":"良","source":source}
            changed=True
    if changed and source not in record.setdefault("sources",[]):record["sources"].append(source)
    return changed

def archive_rows(wanted):
    manifest=load(CACHE/"manifest.json",{}).get("archive",{})
    path=CACHE/(manifest.get("path") or "history-source.tar.gz")
    if not path.exists():return
    with tarfile.open(path,"r:gz") as tar:
        for member in tar:
            m=re.search(r"/race_results/\d{4}/(\d{12})\.csv$",member.name)
            if not m or m.group(1) not in wanted or not member.isfile():continue
            try:
                f=tar.extractfile(member)
                if f:yield m.group(1),csv_rows(f.read().decode("utf-8-sig")),"archive"
            except Exception as exc:print("ARCHIVE INVALID",m.group(1),str(exc),flush=True)
def backfill_rows(day):
    d=load(CACHE/"backfill"/day[:4]/(day+".json"),{})
    pairs=d.get("pairs") or {}
    if int(day[:4])<BASE_RESEARCH_START:
        pairs=load(CACHE/"research_extension"/day[:4]/"pairs"/(day+".json"),{})
    for rid,pair in pairs.items():
        try:yield rid,csv_rows(pair["result"]),pair.get("source") or "validated-backfill"
        except Exception as exc:print("BACKFILL INVALID",rid,str(exc),flush=True)
def retry_due(record,at):
    """Earliest safe retry for an incomplete race; malformed legacy timestamps are due now."""
    last=record.get("lastAttempt")
    if not last:return at
    try:
        previous=datetime.fromisoformat(last)
        if previous.tzinfo is None:previous=previous.replace(tzinfo=timezone.utc)
        return previous+RETRY_INTERVAL
    except (TypeError,ValueError):return at

def fill_race_track_condition(record):
    """One race has one recorded surface condition; propagate only unanimous valid facts."""
    rows=record.get("rows",{})
    values={clean(r.get("track_condition")) for r in rows.values() if clean(r.get("track_condition"))}
    if len(values)!=1 or not values.issubset({"良","稍重","重","不良"}):
        return 0
    condition=next(iter(values))
    count=0
    for row in rows.values():
        if not clean(row.get("track_condition")):
            row["track_condition"]=condition
            count+=1
    return count

TRACK_VENUES=("札幌","函館","福島","新潟","東京","中山","中京","京都","阪神","小倉")

def parse_track_condition(text,rid,day,rows):
    """Accept only the exact result header, never another race or a meeting forecast."""
    if not re.fullmatch(r"20\d{10}",rid) or not 1<=int(rid[4:6])<=10:
        raise ValueError("invalid race identity")
    target=date.fromisoformat(day)
    if int(rid[:4])!=target.year:
        raise ValueError("race year mismatch")
    text=unicodedata.normalize("NFKC",text)
    venue=TRACK_VENUES[int(rid[4:6])-1]
    pattern=(rf"(?<!\d)0?{int(rid[-2:])}\s*R\s+{target.year}年\s*0?{target.month}月\s*0?{target.day}日"
             rf"\s*(?:\([^)]*\))?\s*0?{int(rid[6:8])}回\s*{venue}\s*0?{int(rid[8:10])}日")
    match=re.search(pattern,text)
    if not match:
        raise ValueError("result header identity mismatch")
    header=text[match.end():match.end()+350]
    header=re.split(r"払戻金|競走成績|本賞金",header,maxsplit=1)[0]
    # Obstacle results can display a compound course, e.g. 障害・芝・外→内.
    course=re.search(r"(障害|障|ダート|芝)(?:\s*[・･]\s*(?:芝|ダート))?\s*[・･右左内外直線→←\s]*?(\d{3,4})\s*m",header)
    cond=re.search(r"馬場(?:状態)?\s*[:：]?\s*(不良|稍重|良|重)(?![一-龯])",header)
    if not course or not cond:
        raise ValueError("result header condition unavailable")
    surface={"障害":"障"}.get(course.group(1),course.group(1))
    surfaces={clean(r.get("surface")) for r in rows.values() if clean(r.get("surface"))}
    surfaces={{"障害":"障","ダ":"ダート"}.get(v,v) for v in surfaces}
    distances={integer(r.get("distance_m")) for r in rows.values() if integer(r.get("distance_m"))}
    if surfaces!={surface} or distances!={int(course.group(2))}:
        raise ValueError("result header course mismatch")
    return cond.group(1)

def sportsnavi_html(rid):
    url=f"{facts.SPORTSNAVI_BASE}/race/result/{rid[2:]}"
    return fetch_html(url,timeout=8,limit=3_000_000,opener=urlopen),url

def apply_track_header(html,url,rid,day,record):
    from bs4 import BeautifulSoup
    soup=BeautifulSoup(html,"lxml")
    # Condition badges sometimes consist only of an image with an alt label.
    for img in soup.find_all("img",alt=True):
        alt=clean(img["alt"])
        if alt in ("良","稍重","重","不良"):
            img.replace_with(" "+alt+" ")
    value=parse_track_condition(soup.get_text(" ",strip=True),rid,day,record["rows"])
    current={clean(r.get("track_condition")) for r in record["rows"].values() if clean(r.get("track_condition"))}
    if current and current!={value}:
        raise ValueError("conflicting track condition")
    for row in record["rows"].values():
        if not clean(row.get("track_condition")):
            row["track_condition"]=value
    record.setdefault("sources",[])
    if url not in record["sources"]:
        record["sources"].append(url)
    record["trackConditionSource"]=url

def fetch_track_condition(rid,day,record,race):
    """Try the exact header, then parse the SAME response rather than refetching it."""
    html,url=sportsnavi_html(rid)
    try:
        apply_track_header(html,url,rid,day,record)
    except ValueError:
        frame,_=facts.parse_sportsnavi_full_result(html,rid,date.fromisoformat(day))
        rows=normalize(frame.to_dict("records"))
        validate(rows,race,day)
        merge(record,rows,url)
        fill_race_track_condition(record)

def source_error_kind(exc):
    message=str(exc).lower()
    if isinstance(exc,ValueError):
        if any(v in message for v in ("mismatch","conflicting","duplicate","identity")):
            return "identity_conflict"
        return "parse_error"
    if any(v in message for v in ("429","rate limit","403","forbidden")):
        return "access_restricted"
    if any(v in message for v in ("not found","cannot parse","not parsed","missing race name","unavailable")) and "http" not in message:
        return "parse_error"
    return "fetch_error"

def source_order(diagnostics,purpose):
    """Prefer the higher observed gap-closing rate only with adequate evidence.
    Always retain both sources and preserve the default order for conflicts.
    """
    default=("sportsnavi","netkeiba")
    if purpose=="conflict":return default
    stats=diagnostics.get("byPurpose",{}).get(purpose,{})
    a,b=(stats.get(s,{}) for s in default)
    if min(a.get("attempts",0),b.get("attempts",0))<10:return default
    def rate(s):return (s.get("resolved",0)+1)/(s["attempts"]+2)
    return default[::-1] if rate(b)-rate(a)>=.15 else default

def record_source_outcome(diagnostics,purpose,source,before,after,seconds,error=None,rid=None):
    stats=diagnostics.setdefault("byPurpose",{}).setdefault(purpose,{}).setdefault(source,{})
    outcome=source_error_kind(error) if error is not None else "resolved" if after==0 else "improved" if after<before else "no_progress"
    stats["attempts"]=stats.get("attempts",0)+1
    stats[outcome]=stats.get(outcome,0)+1
    stats["milliseconds"]=stats.get("milliseconds",0)+max(0,round(seconds*1000))
    if error is not None:
        recent=diagnostics.setdefault("recentErrors",[])
        recent.append({"raceId":rid,"source":source,"purpose":purpose,"kind":outcome,"message":str(error)[:250]})
        del recent[:-40]
        if outcome=="parse_error":
            print("::warning::Raw result parse failed: "+str(rid)+" "+source,flush=True)
    return outcome

def unresolved_count(record,race):
    return sum(missing(record.get("rows",{}),race).values())+len(record.get("conflicts",[]))

def archive_scan_needed(previous,revision):
    return not revision or previous.get("archiveScanRevision")!=revision or previous.get("archiveScanVersion")!=ARCHIVE_SCAN_VERSION

def collect(minutes,max_web):
    started=time.monotonic();deadline=started+60*minutes
    input_revision=source_revision()
    expected=expected_days();race_map={r["raceId"]:(day,r) for day,rs in expected.items() for r in rs}
    records={day:read_day(day) for day in expected}
    previous=load(STORE/"coverage.json",{}) or {}
    diagnostics=load(STORE/"source_diagnostics.json",{"version":1}) or {"version":1}
    # Reuse both archives first when their immutable source revision has changed.
    wanted={rid for rid,(day,r) in race_map.items() if missing(records[day].get(rid,{}).get("rows",{}),r)}
    def accept(rid,rows,source):
        if rid not in race_map:return
        day,race=race_map[rid]
        validate(rows,race,day);rec=records[day].setdefault(rid,{})
        merge(rec,rows,source)
    if archive_scan_needed(previous,input_revision):
        for day in expected:
            for rid,rows,source in backfill_rows(day):
                if rid in wanted:
                    try:accept(rid,rows,source)
                    except ValueError as exc:print("BACKFILL MISMATCH",rid,str(exc),flush=True)
        for rid,rows,source in archive_rows(wanted):
            try:accept(rid,rows,source)
            except ValueError as exc:print("ARCHIVE MISMATCH",rid,str(exc),flush=True)
    else:
        print("ARCHIVE SCAN SKIPPED: unchanged input revision",flush=True)
    corrected=0
    for correction in load(ROOT/"scripts/jra/official_raw_corrections.json",[]):
        rid=correction["raceId"];day=correction["date"]
        if rid not in race_map or race_map[rid][0]!=day:
            continue
        rec=records[day].get(rid,{})
        if apply_official_correction(rec,correction,rid,day):
            corrected+=1
        else:
            print("OFFICIAL CORRECTION IDENTITY MISMATCH",rid,flush=True)
    # Official JRA result for the 2022 Stayers Stakes; independent of the
    # SportsNavi header parser. Match exact date, race ID, roster and course.
    for day,rid in (("2022-12-03","202206050111"),("2026-12-05","202606050111")):
        if rid in race_map and race_map[rid][0]==day:
            rec=records[day].get(rid,{})
            if apply_verified_stayers_track(rec,rid,day,race_map[rid][1]):
                corrected+=1
    print("OFFICIAL CORRECTIONS VERIFIED",corrected,flush=True)
    propagated=0
    for day,rs in records.items():
        for rec in rs.values():
            propagated+=fill_race_track_condition(rec)
        if rs:save_day(day,rs)
    print("RACE CONDITION PROPAGATED",propagated,flush=True)
    queue=[]
    queue_time=datetime.now(timezone.utc)
    for rid,(day,race) in race_map.items():
        rec=records[day].get(rid,{})
        gaps=missing(rec.get("rows",{}),race)
        if (gaps or rec.get("conflicts")) and retry_due(rec,queue_time)<=queue_time:
            queue.append((not bool(gaps.get("race") or gaps.get("runner")),rec.get("lastAttempt",""),day,rid))
    # Missing races first; then rotate all incomplete fields by oldest attempt.
    # Never keep retrying one unavailable site/race at the expense of later races.
    queue.sort()
    for _,_,day,rid in queue[:max_web]:
        if time.monotonic()>=deadline:break
        race=race_map[rid][1];rec=records[day].setdefault(rid,{})
        errors=[]
        gaps=missing(rec.get("rows",{}),race)
        purpose="conflict" if rec.get("conflicts") else "track" if set(gaps)=={"track_condition"} else "full"
        attempted=False
        for source in source_order(diagnostics,purpose):
            if time.monotonic()>=deadline:break
            before=unresolved_count(rec,race)
            if not before:break
            attempted=True;at=time.monotonic();error=None
            try:
                if source=="sportsnavi" and purpose=="track":
                    fetch_track_condition(rid,day,rec,race)
                else:
                    fetch=facts.fetch_sportsnavi_result if source=="sportsnavi" else facts.fetch_netkeiba_result_with_fallback
                    frame,_,url=fetch(rid,date.fromisoformat(day))
                    accept(rid,normalize(frame.to_dict("records")),url)
                    fill_race_track_condition(rec)
            except Exception as exc:
                error=exc;errors.append(source+": "+str(exc)[:500])
            after=unresolved_count(rec,race)
            outcome=record_source_outcome(diagnostics,purpose,source,before,after,time.monotonic()-at,error,rid)
            print("RAW SOURCE",rid,purpose,source,outcome,before,after,flush=True)
            if not after:break
        if not attempted:continue
        rec["lastAttempt"]=now()
        if errors:rec["errors"]=errors
        else:rec.pop("errors",None)
        save_day(day,records[day])
        write(STORE/"source_diagnostics.json",diagnostics)
    years={};all_missing=Counter();source_counts=Counter();conflicts=0;conflict_races=[];digest=hashlib.sha256()
    retry_time=datetime.now(timezone.utc);pending=ready=0;next_retry=None
    for day,races in expected.items():
        y=years.setdefault(day[:4],dict(expected=0,acquired=0,complete=0,runnerMissing=0,conflicts=0))
        for race in races:
            rid=race["raceId"];rec=records[day].get(rid,{});rows=rec.get("rows",{});gaps=missing(rows,race)
            y["expected"]+=1;y["acquired"]+=bool(rows);y["complete"]+=not gaps and not rec.get("conflicts")
            y["runnerMissing"]+=gaps.get("runner",0);y["conflicts"]+=bool(rec.get("conflicts"))
            if rec.get("conflicts"):
                conflict_races.append({"raceId":rid,"date":day,"fields":rec["conflicts"]})
            if gaps or rec.get("conflicts"):
                pending+=1
                due=retry_due(rec,retry_time)
                if due<=retry_time:ready+=1
                next_retry=due if next_retry is None else min(next_retry,due)
            all_missing.update(gaps);source_counts.update(urlparse(v).hostname or v for v in rec.get("sources",[]));conflicts+=bool(rec.get("conflicts"))
            digest.update(json.dumps([rid,rows,rec.get("conflicts",[])],ensure_ascii=False,sort_keys=True,separators=(",",":")).encode())
    result={"version":VERSION,"inputRevision":input_revision,"archiveScanRevision":input_revision,"archiveScanVersion":ARCHIVE_SCAN_VERSION,"updatedAt":now(),"years":years,"missingFields":dict(all_missing),
            "sources":dict(source_counts),"conflictingRaces":conflicts,"conflictDetails":conflict_races,"fingerprint":digest.hexdigest(),
            "retry":{"pendingRaces":pending,"readyRaces":ready,"nextRetryAt":next_retry.isoformat() if next_retry else None}}
    write(STORE/"coverage.json",result);print("RAW COVERAGE",years,flush=True)
    return result

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--minutes",type=float,default=18);p.add_argument("--max-web",type=int,default=40)
    a=p.parse_args();collect(a.minutes,a.max_web)
