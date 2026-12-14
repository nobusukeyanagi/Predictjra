"""Reconstruct missing historical picks from verified, strictly pre-race facts.

This is not a prospective prediction. Never pass the target race outcome,
market odds, popularity, body weight or nonstarter labels to a predictor.
"""
from copy import deepcopy
from datetime import datetime
import math
import re
import subprocess
from pathlib import Path

import update_races as legacy
from update_races_v2 import is_debut_race_record
import predict_engine as engine
import settlement_rules as settlement
import unified_main as unified
import raw_racing_data as raw
from core.race_data_coverage import integer, name, clean
from prediction_logic_production import market_strength

ROOT=Path(__file__).resolve().parents[1]
ASSETS=("data/popularity_model.json","data/popularity_model_20260815_16.json",
        "data/popularity_model_v54.joblib","data/time_baselines.json")
TARGET_FIELDS=("race_id","date","race_name","surface","distance_m","horse_number",
               "horse_name","horse_id","sex_age","weight_carried","jockey","jockey_id","trainer","trainer_id","waku")

def needs_prediction(race):
    return bool(race.get("result") and not race.get("prediction") and
                not is_debut_race_record(race) and race.get("raceGrade")!="新")

def verify_calibration(day):
    # A calibration published on/after the target day is not an as-of input.
    for path in ASSETS:
        if not (ROOT/path).exists():continue
        modified=subprocess.check_output(["git","log","-1","--format=%cs","--",path],cwd=ROOT,text=True).strip()
        if not modified or modified>=day:
            raise ValueError("No verified pre-date calibration: "+path)

def historical_run(row,field,winner):
    finish=integer(row.get("finish_position"))
    if not finish:return None
    def number(key):return engine.parse_float(row.get(key))
    def seconds(v):
        try:
            parts=str(v).split(":")
            return float(parts[0])*60+float(parts[1]) if len(parts)==2 else float(v)
        except (ValueError,TypeError):return math.nan
    time=seconds(row.get("time"));margin=max(0.,time-winner) if math.isfinite(time) and math.isfinite(winner) else math.nan
    pop=integer(row.get("popularity"))
    return {"date":row["date"],"venue":legacy.race_meta(row["race_id"])[0],
            "finish":finish,"field":field,"popularity":pop,"odds":number("win_odds"),
            "marketStrength":market_strength(pop,field),"classLevel":engine.parse_class_level(row.get("race_name","")),
            "carriedWeight":number("weight_carried"),"surface":engine.normalize_surface(row.get("surface","")),
            "distance":engine.parse_distance(row.get("distance_m","")),"trackCondition":row.get("track_condition",""),
            "time":row.get("time",""),"timeSeconds":time,"last3f":number("last_3f"),
            "positions":[int(x) for x in re.findall(r"\d+",row.get("passing_order",""))],"margin":margin}

def prior_histories(day,ids,store=None):
    store=Path(store) if store is not None else raw.STORE/"days"
    histories={i:[] for i in ids}
    def seconds(v):
        try:
            parts=str(v).split(":")
            return float(parts[0])*60+float(parts[1]) if len(parts)==2 else float(v)
        except (TypeError,ValueError):return math.nan
    import gzip,json
    for path in sorted(store.glob("20??/20??-??-??.json.gz"),reverse=True):
        past=path.name[:10]
        if past>=day:continue
        if all(len(v)>=5 for v in histories.values()):break
        records=json.loads(gzip.decompress(path.read_bytes()))
        for rid,record in records.items():
            if not record.get("sources") or record.get("conflicts"):continue
            rows=record.get("rows",{})
            winner=next((seconds(r.get("time")) for r in rows.values() if integer(r.get("finish_position"))==1),math.nan)
            for r in rows.values():
                hid=r.get("horse_id")
                if hid not in histories or len(histories[hid])>=5 or r.get("date")!=past or r.get("race_id")!=rid:continue
                h=historical_run(r,len(rows),winner)
                if h:histories[hid].append(h)
    return histories

def target_card(race,day,record,histories):
    rid=race["raceId"]
    if not record or not record.get("sources"):raise ValueError("Verified raw race unavailable")
    if any(str(c).rsplit(":",1)[-1] in TARGET_FIELDS for c in record.get("conflicts",[])):
        raise ValueError("Conflicting pre-race fact")
    rows=record.get("rows",{})
    # Strict roster match. Do not use finishing order or exclude nonstarters.
    expected={str(k):name(v) for k,v in (race.get("horseNames") or {}).items()}
    n=int(race.get("horseCount") or 0)
    if not 5<=n<=18 or set(expected)!=set(map(str,range(1,n+1))) or set(rows)!=set(expected):
        raise ValueError("Complete independently stored roster required")
    clean_rows=[]
    for no in range(1,n+1):
        r=rows[str(no)]
        if r.get("race_id")!=rid or r.get("date")!=day or integer(r.get("horse_number"))!=no or not expected[str(no)] or name(r.get("horse_name"))!=expected[str(no)]:
            raise ValueError("Raw roster/date mismatch")
        if not r.get("horse_id") or not r.get("sex_age") or not r.get("weight_carried") or not r.get("jockey") or not r.get("trainer"):
            raise ValueError("Incomplete pre-race runner information")
        clean_rows.append({k:r.get(k) for k in TARGET_FIELDS})
    first=clean_rows[0]
    if any(any(r[k]!=first[k] for k in ("race_name","surface","distance_m")) for r in clean_rows):
        raise ValueError("Inconsistent race conditions")
    race_name=clean(first.get("race_name"))
    surface=engine.normalize_surface(first.get("surface",""))
    distance=engine.parse_distance(first.get("distance_m",""))
    if not race_name or not surface or not math.isfinite(distance):raise ValueError("Incomplete race conditions")
    if "新馬" in race_name or race.get("raceGrade")=="新":raise ValueError("Debut race excluded")
    entries=[]
    for r in clean_rows:
        history=deepcopy(histories.get(r["horse_id"],[]))
        if any(h["date"]>=day for h in history):raise ValueError("Target/future result in history")
        entries.append({"no":int(r["horse_number"]),"name":r["horse_name"],"horseId":r["horse_id"],
            "age":engine.parse_age(r["sex_age"]),"jockeyName":r["jockey"],"jockeyId":r.get("jockey_id") or "",
            "trainerName":r["trainer"],"trainerId":r.get("trainer_id") or "",
            "currentCarriedWeight":engine.parse_float(r["weight_carried"]),"histories":history[:5]})
    if not any(e["histories"] for e in entries):raise ValueError("No verified prior horse runs")
    venue,no=legacy.race_meta(rid)
    return {"raceId":rid,"targetDate":day,"venue":venue,"raceNo":no,"raceName":race_name,
            "surface":surface,"distanceM":distance,"classLevel":engine.parse_class_level(race_name),
            "entries":entries,"qualityWarnings":["Historical recovery from verified raw roster and prior runs"]}

def recover_day(data,day,diagnostics):
    iso=day["date"]
    missing=[r for r in day["races"] if needs_prediction(r)]
    if not missing:return 0
    records=raw.read_day(iso)
    candidates=[];errors=[]
    try:verify_calibration(iso)
    except Exception as exc:
        diagnostics["predictionRecoveryErrors"]=[{"raceId":r["raceId"],"error":str(exc)} for r in missing]
        return 0
    ids={r["horse_id"] for race in missing for r in records.get(race["raceId"],{}).get("rows",{}).values() if r.get("horse_id")}
    histories=prior_histories(iso,ids)
    context=None
    for original in missing:
        rid=original["raceId"]
        try:
            record=records.get(rid,{})
            card=target_card(original,iso,record,histories)
            built=engine.build_prediction(card)
            # Construct an isolated pre-race record, not a copy of the result.
            r={k:deepcopy(original[k]) for k in ("raceId","horseCount","horseNames","horseFrames","venue","raceNo") if k in original}
            r.update(raceName=card["raceName"],prediction=built["prediction"],danger=built["danger"],
                     predictionDisabled=False,predictionDisabledReason="",modelMeta=built["modelMeta"])
            r["modelMeta"]["marketHorseIds"]={str(e["no"]):e["horseId"] for e in card["entries"]}
            if context is None:context=unified.live_context(data,iso)
            unified.apply_live(r,iso,context)
            candidates.append((original,r,record))
        except Exception as exc:errors.append({"raceId":rid,"error":str(exc)})
    if candidates:
        try:
            from promotion_gate import live_context as adopted_context,apply_live as adopted_apply
            pre=[r for _,r,_ in candidates]
            ctx=adopted_context(data,iso,pre)
            for r in pre:adopted_apply(r,iso,ctx)
        except Exception as exc:
            errors.extend({"raceId":r["raceId"],"error":str(exc)} for _,r,_ in candidates)
            candidates=[]
    changed=0
    for original,pre,record in candidates:
        try:
            result=deepcopy(original["result"])
            legacy.validate_result_payload(result,original["raceId"])
            recovered={**deepcopy(original),**pre,"result":result,"historicalReconstruction":True,
                       "predictionRecovery":{"method":"verified-raw-prior-runs-v1","asOfDate":iso,
                                             "reconstructedAt":datetime.now(legacy.JST).isoformat(),
                                             "originallyPublished":False}}
            recovered["dataSources"]={**original.get("dataSources",{}),"predictionRecovery":list(record["sources"])}
            settlement.normalize(recovered)
            if recovered["result"]!=original["result"]:raise ValueError("Official result changed")
            original.clear();original.update(recovered);changed+=1
        except Exception as exc:errors.append({"raceId":original["raceId"],"error":str(exc)})
    diagnostics["predictionRecoveryErrors"]=errors
    diagnostics["reconstructedPredictions"]=changed
    print("PREDICTION RECOVERY",iso,"reconstructed",changed,"unresolved",len(errors),errors[:4],flush=True)
    return changed
