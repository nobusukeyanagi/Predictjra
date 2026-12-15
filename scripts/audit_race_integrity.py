"""Read-only checks of published race identities and official payout structure.
Report existing discrepancies before deciding which checks should gate publication.
No source facts or predictions are modified.
"""
import argparse
import json
import re
from collections import Counter
from datetime import date
from pathlib import Path
from core.post_settlement import verified_settled_result

def integer(v):
    if isinstance(v,bool):
        return None
    try:
        n=int(v)
        return n if float(v)==n else None
    except (ValueError,TypeError,OverflowError):
        return None

def horse_list(values):
    if not isinstance(values,list):
        return None
    nums=[integer(v) for v in values]
    if any(n is None or not 1<=n<=18 for n in nums) or len(nums)!=len(set(nums)):
        return None
    return nums

def check_race(r,day):
    issues=set()
    rid=str(r.get("raceId",""))
    if not re.fullmatch(r"\d{12}",rid) or rid[:4]!=day[:4] or not 1<=int(rid[4:6])<=10 or not 1<=int(rid[-2:])<=12:
        issues.add("race_identity")
    elif integer(r.get("raceNo"))!=int(rid[-2:]):
        issues.add("race_number")
    roster=r.get("horseNames") or {}
    if not roster:
        roster={str(h.get("no")):h.get("name") for h in ((r.get("modelMeta") or {}).get("indexDetail") or {}).get("horses",[])}
    roster_nums={integer(n) for n in roster}
    if None in roster_nums or any(not 1<=n<=18 for n in roster_nums if n is not None):
        issues.add("roster_numbers")
    roster_nums.discard(None)
    count=integer(r.get("horseCount"))
    if count is not None and (not 1<=count<=18 or len(roster_nums)>count):
        issues.add("roster_count")
    result=r.get("result")
    if not result:
        if r.get("status") in ("hit","miss","result-only"):
            issues.add("finished_without_result")
        return issues
    if not isinstance(result,dict):
        return issues|{"result_structure"}
    places=result.get("places")
    groups=[horse_list(g) for g in places] if isinstance(places,list) else []
    if not groups or any(not g for g in groups):
        return issues|{"finish_groups"}
    ordered=[n for g in groups for n in g]
    if len(ordered)!=len(set(ordered)):
        issues.add("finish_duplicate")
    if roster_nums and not set(ordered)<=roster_nums:
        issues.add("finish_outside_roster")
    if len(ordered)<3:
        issues.add("finish_top3_short")
    if "settledPlaces" in result:
        if not verified_settled_result(rid,result):
            return issues|{"unverified_post_settlement"}
        groups=result["settledPlaces"]
        ordered=[n for g in groups for n in g]
        if roster_nums and not set(ordered)<=roster_nums:
            issues.add("settlement_outside_roster")
    ranks={n:i for i,g in enumerate(groups) for n in g}
    # Dead heats allow any order within a tie. A paid combination must
    # contain the first three finishers, permitting ties at the boundary.
    if len(ordered)>=3:
        boundary=ranks[ordered[2]]
        required={n for n in ordered if ranks[n]<boundary}
        allowed={n for n in ordered if ranks[n]<=boundary}
    else:
        required=allowed=set(ordered)
    for key,size in (("winPayouts",1),("trifectas",3)):
        payouts=result.get(key)
        if not isinstance(payouts,list):
            issues.add(key+"_structure")
            continue
        combos=set()
        for p in payouts:
            if not isinstance(p,dict):
                issues.add(key+"_entry")
                continue
            horses=horse_list(p.get("horses"))
            amount=integer(p.get("payout"))
            if amount is None or amount<=0 or amount%10:
                issues.add(key+"_amount")
            if not horses or len(horses)!=size:
                issues.add(key+"_horses")
                continue
            combo=tuple(horses)
            if combo in combos:
                issues.add(key+"_duplicate")
            combos.add(combo)
            if key=="winPayouts" and horses[0] not in groups[0]:
                issues.add("win_not_winner")
            if key=="trifectas" and (not required<=set(horses)<=allowed or any(n not in ranks for n in horses) or any(ranks[x]>ranks[y] for x,y in zip(horses,horses[1:]))):
                issues.add("trifecta_finish_mismatch")
        if key=="winPayouts" and {c[0] for c in combos}!=set(groups[0]):
            issues.add("win_payout_coverage")
        if key=="trifectas" and len(ordered)>=3 and not combos:
            issues.add("trifecta_missing")
    return issues

def audit(root):
    sources=[root/"data/races.json",*sorted((root/"data/history_years").glob("????-??.json"))]
    counts=Counter(); examples=[];seen={};day_seen=set();n=0
    for path in sources:
        payload=json.loads(path.read_text(encoding="utf-8"))
        for day in payload["days"]:
            d=day["date"]
            date.fromisoformat(d)
            if d in day_seen:
                counts["duplicate_date"]+=1
            day_seen.add(d)
            for race in day["races"]:
                n+=1
                rid=str(race.get("raceId",""))
                issues=check_race(race,d)
                if rid in seen:
                    issues.add("duplicate_race")
                seen[rid]=d
                counts.update(issues)
                if issues and len(examples)<30:
                    examples.append({"date":d,"raceId":rid,"issues":sorted(issues)})
    return {"races":n,"uniqueRaces":len(seen),"dates":len(day_seen),"issues":dict(sorted(counts.items())),"examples":examples}

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("root",type=Path)
    result=audit(p.parse_args().root)
    print("RACE INTEGRITY",json.dumps(result,ensure_ascii=False),flush=True)
    if result["issues"]:
        print("::warning::Published race integrity audit found discrepancies; review before enabling strict gate.",flush=True)
