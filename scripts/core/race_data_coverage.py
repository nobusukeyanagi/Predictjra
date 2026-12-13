"""Shared race-data completeness rules; standard library and no network."""
import csv
import gzip
import io
import json
import math
import re
import unicodedata
from collections import Counter
from datetime import datetime, timezone
from core.json_io import read_json
from core.policy import BASE_RESEARCH_START

REQUIRED=("horse_name","horse_id","sex_age","weight_carried","jockey","trainer","surface","distance_m","waku")
PERFORMANCE=("time","last_3f","passing_order","popularity","win_odds","track_condition")
def integer(v):
    try:
        f=float(v);return int(f) if math.isfinite(f) and f==int(f) else None
    except (ValueError,TypeError):return None
FIELDS=("race_id","date","race_name","surface","distance_m","direction","weather","track_condition",
        "finish_position","waku","horse_number","horse_name","horse_id","sex_age","weight_carried",
        "jockey","jockey_id","trainer","trainer_id","time","margin","popularity","win_odds",
        "last_3f","passing_order","horse_weight")
def clean(v):
    if v is None:return ""
    s=unicodedata.normalize("NFKC",str(v)).strip()
    return "" if s.lower() in ("nan","none","null","nat","-","--") else s
def name(v):return re.sub(r"\s+","",clean(v))
def normalize(rows):
    out={}
    for raw in rows:
        r={k:clean(raw.get(k)) for k in FIELDS}
        n=integer(r["horse_number"])
        if n is None or not 1<=n<=18 or str(n) in out:raise ValueError("invalid/duplicate runner number")
        r["horse_number"]=str(n)
        for k in ("horse_id","jockey_id","trainer_id"):
            r[k]=re.sub(r"\.0$","",r[k])
        r["date"]=r["date"].replace("/","-")[:10]
        out[str(n)]=r
    if not out:raise ValueError("empty result")
    return out
def csv_rows(s):return normalize(csv.DictReader(io.StringIO(s.lstrip("\ufeff"))))
# Group the existing mandatory-field and reconciliation checks without changing
# the acquisition gate or the definition of a complete race.
CATEGORY_FIELDS={
    "race": ("race_id","date","race_name","class","surface","distance_m","direction","weather","track_condition"),
    "horse": ("waku","horse_number","horse_name","horse_id","sex_age","weight_carried","horse_weight"),
    "people": ("jockey","jockey_id","trainer","trainer_id"),
    "performance": ("finish_position","time","margin","last_3f","passing_order"),
    "market": ("popularity","win_odds"),
}
CATEGORY_KEYS=tuple(CATEGORY_FIELDS)
FIELD_CATEGORY={field:category for category,fields in CATEGORY_FIELDS.items() for field in fields}

def category_gaps(rows, race, has_class, conflicts=(), gaps=None):
    if not rows:
        return set(CATEGORY_KEYS)
    gaps=missing(rows,race) if gaps is None else gaps
    categories=set()
    if not has_class:
        categories.add("race")
    for field in (*gaps, *(str(c).rsplit(":",1)[-1] for c in conflicts or ())):
        if field=="runner":
            categories.update(("horse","people","performance","market"))
        elif field in FIELD_CATEGORY:
            categories.add(FIELD_CATEGORY[field])
        else:
            categories.update(CATEGORY_KEYS)
    return categories

def expected_days(root):
    days={}
    for p in sorted((root/"data/history_years").glob("20??-??.json")):
        for d in read_json(p,{}).get("days",[]):days[d["date"]]=d
    for d in read_json(root/"data/races.json",{}).get("days",[]):
        if d.get("races") and all(r.get("result") and r.get("status") in ("hit","miss","result-only") for r in d["races"]):days[d["date"]]=d
    import research_period as extension
    index=extension.registry(root)
    for year in extension.verified_years(index):
        for path in index["years"][str(year)]["files"]:
            for d in read_json(root/path,{}).get("days",[]):days[d["date"]]=d
    return {day:d["races"] for day,d in sorted(days.items()) if day>=f"{min([BASE_RESEARCH_START,*extension.verified_years(index)])}-01-01"}
def missing(rows,race):
    roster={str(k) for k in (race.get("horseNames") or {})}
    if not roster:roster={str(h["no"]) for h in (race.get("modelMeta") or {}).get("indexDetail",{}).get("horses",[])}
    non={str(n) for n in (race.get("modelMeta") or {}).get("nonStarters",[])}
    missing_roster=sorted(roster-set(rows)-non)
    counts=Counter()
    if missing_roster:counts["runner"]=len(missing_roster)
    if not rows:counts["race"]=1;return dict(counts)
    if not roster and race.get("horseCount") and len(rows)<int(race["horseCount"])-len(non):
        counts["runner"]=int(race["horseCount"])-len(non)-len(rows)
    for n,r in rows.items():
        if n in non:continue
        for k in REQUIRED:
            if not r.get(k):counts[k]+=1
        if integer(r.get("finish_position")) is not None:
            for k in PERFORMANCE:
                if not r.get(k):counts[k]+=1
            if integer(r["finish_position"])!=1 and not r.get("margin"):counts["margin"]+=1
    return dict(counts)

def combined_counts(days,read_day,grade_for):
    """Join separately acquired facts by race ID and exact date, once per race."""
    years={}
    for day,races in days.items():
        records=read_day(day)
        y=years.setdefault(day[:4],{"expected":0,"acquired":0,"complete":0,
                                    "classKnown":0,"classMissing":0,
                                    "categoryMissing":dict.fromkeys(CATEGORY_KEYS,0)})
        for race in races:
            rec=records.get(race["raceId"],{})
            rows=rec.get("rows",{})
            has_class=bool(grade_for(day,race))
            y["expected"]+=1
            y["acquired"]+=bool(rows) or has_class
            gaps=missing(rows,race)
            conflicts=rec.get("conflicts",())
            y["complete"]+=bool(rows) and has_class and not gaps and not conflicts
            for category in category_gaps(rows,race,has_class,conflicts,gaps):
                y["categoryMissing"][category]+=1
            y["classKnown"]+=has_class
            y["classMissing"]+=not has_class
    return years

def extension_counts(expected, checkpoint, classes, year):
    """Preserve the public coverage schema even before any results are acquired."""
    from race_grade_backfill import CODES
    class_ids={rid for rid,code in classes.items()
               if len(rid)==12 and rid.isdigit() and rid.startswith(str(year)) and code in CODES}
    results=max(0,min(expected,int(checkpoint.get("acquired",0))))
    complete=max(0,min(results,int(checkpoint.get("complete",0))))
    known=min(expected,max(complete,len(class_ids),int(checkpoint.get("classKnown",0))))
    # For old checkpoints the overlap is unknown: use a conservative lower bound.
    acquired=min(expected,max(results,known,int(checkpoint.get("publicAcquired",0))))
    return {"expected":expected,"acquired":acquired,"complete":complete,
            "classKnown":known,"classMissing":expected-known}

def extension_detail(folder, expected, classes, year):
    """Read committed result pairs, including pre-activation checkpoints."""
    from race_grade_backfill import CODES,grade
    calendar=read_json(folder/"calendar.json",{}) or {}
    class_ids={rid for rid,code in classes.items()
               if len(rid)==12 and rid.isdigit() and rid.startswith(str(year)) and code in CODES}
    seen=set()
    acquired=set()
    complete=0
    categories=dict.fromkeys(CATEGORY_KEYS,0)
    for day,ids in sorted(calendar.items()):
        pairs=read_json(folder/"pairs"/(day+".json"),{}) or {}
        for rid in ids:
            if rid in seen or not rid.startswith(str(year)):
                continue
            seen.add(rid)
            pair=pairs.get(rid)
            rows={}
            has_class=rid in class_ids
            if pair:
                acquired.add(rid)
                try:
                    rows=csv_rows(pair["result"])
                    has_class=has_class or bool(grade(next(iter(rows.values())).get("race_name")))
                    if has_class:
                        class_ids.add(rid)
                except (ValueError,KeyError,TypeError,StopIteration,csv.Error):
                    rows={}
            race={"raceId":rid,"horseCount":len(rows)}
            gaps=missing(rows,race)
            complete+=bool(rows) and has_class and not gaps
            for category in category_gaps(rows,race,has_class,gaps=gaps):
                categories[category]+=1
    # Until enumeration completes, unknown race IDs have no verified result rows.
    for category in CATEGORY_KEYS:
        categories[category]+=max(0,expected-len(seen))
    row=extension_counts(expected,{"acquired":len(acquired),"complete":complete,
        "classKnown":len(class_ids),"publicAcquired":len(acquired|class_ids)},classes,year)
    row["categoryMissing"]=categories
    return row

def combined_coverage(root):
    """Recompute at publication from both committed sources, not stale aggregates."""
    from race_grade_backfill import known,verified_grade
    cache=root/"data/history_cache"
    raw=cache/"raw_racing"
    grade=cache/"race_grades"
    coverage=read_json(raw/"coverage.json",{}) or {}
    class_records={}
    def grade_for(day,race):
        year=day[:4]
        if year not in class_records:
            class_records[year]=read_json(grade/(year+".json"),{}) or {}
        return verified_grade(class_records[year].get(str(race["raceId"])),day) or known(race)
    def day_records(day):
        path=raw/"days"/day[:4]/(day+".json.gz")
        if not path.exists():return {}
        with gzip.open(path,"rt",encoding="utf-8") as stream:return json.load(stream)
    years=combined_counts(expected_days(root),day_records,grade_for)
    # Show the fixed extension even before the research snapshot activates.
    # Do not count scheduled IDs as acquired or add the same race twice.
    import research_period as extension
    extension_times=[]
    for year in extension.EXTENSION_YEARS:
        key=str(year)
        expected=extension.COUNTS[year]
        checkpoint=read_json(root/extension.REL/key/"coverage.json",{}) or {}
        classes=read_json(root/extension.REL/key/"classes.json",{}) or {}
        row=extension_detail(root/extension.REL/key,expected,classes,year)
        current=years.get(key,{})
        if checkpoint.get("updatedAt"):extension_times.append(checkpoint["updatedAt"])
        # Once normal repair has caught up, retain its classification.
        if current.get("expected")==expected and current.get("acquired",0)>=row["acquired"] and current.get("complete",0)>=row["complete"] and current.get("classKnown",0)>=row["classKnown"]:
            continue
        years[key]=row
    # Raw acquisition and class acquisition retain separate operational checkpoints.
    # The public table reflects the latest committed data in either source.
    result={"years":years,"includesRaceClass":True,"updatedAt":coverage.get("updatedAt")}
    if extension_times:
        result["updatedAt"]=max(filter(None,[result["updatedAt"],*extension_times]))
    attempts=read_json(grade/"attempts.json",{}) or {}
    if attempts:
        latest=datetime.fromtimestamp(max(attempts.values()),timezone.utc).isoformat()
        result["updatedAt"]=max(filter(None,(result["updatedAt"],latest)))
    return result
