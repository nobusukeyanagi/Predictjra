"""Full research-only common-rule evidence for initial parent selection.

Reads the verified period seed and its frozen input revisions. Never creates
a canonical round, changes adoption, or writes to the production tree.
"""
import argparse
import gzip
import json
import os
from pathlib import Path
from time import perf_counter
from collections import defaultdict

from core.renewal_layout import fingerprint, RESEARCH_YEARS
from core.index_score_cache import effective_model_config
from core.json_io import atomic_write_bytes

ROOT=Path(__file__).resolve().parents[1]
STORE=ROOT/"data/history_cache/continuous_lab"
SEED=STORE/"parent_period_seed.json"
VERSION="renewal-full-evidence-v1"

def read(path):
    return json.loads(path.read_text(encoding="utf-8"))

def hold():
    assert read(ROOT/"scripts/research_maintenance.json")["pauseAfterRound"]==200
    assert read(STORE/"state.json")["round"]==201
    for name in ("plan.json","report.json"):
        assert not (STORE/"rounds"/"201"/name).exists()

def model_structure(spec):
    # Selection theories vary the selection rule, not the score generator.
    if spec["family"]=="expanded":
        return {"family":"expanded","config":effective_model_config(spec["config"])}
    if spec["family"] not in ("index","components","market","ensemble"):
        raise ValueError("unknown score family")
    return {"family":spec["family"]}

def inputs():
    hold()
    seed=read(SEED)
    if seed["seedPolicy"]!="five-year-parent-v1" or seed["developmentYears"]!=list(RESEARCH_YEARS) or seed["candidateCount"]!=36 or len(seed["ranked"])!=36 or seed["productionPromoted"] is not False:
        raise ValueError("verified five-year seed required")
    models={}
    records={r["id"]:r for r in seed["ranked"]}
    records.update(seed["controls"])
    counts=None
    for key,r in sorted(records.items()):
        if key!=r["id"]:raise ValueError("invalid seed identity")
        n={str(y):r["yearly"][str(y)]["n"] for y in RESEARCH_YEARS}
        if not all(n.values()) or (counts is not None and n!=counts):
            raise ValueError("unequal research race coverage")
        counts=n
        structure=model_structure(r["spec"])
        mid=fingerprint(structure)
        item=models.setdefault(mid,{"id":mid,"structure":structure,"spec":r["spec"],"theoryIds":[]})
        item["theoryIds"].append(key)
    if len(models)<9:raise ValueError("insufficient distinct models")
    return seed,counts,models

def validate_prediction(p):
    import settlement_rules
    settlement_rules.main_horse(p)
    return [*p["axes"],*p["opponents"]]

def evaluate(mid,destination):
    import continuous_lab as lab
    import raw_racing_research as raw
    import logic_lab as old
    from core.frozen_raw_days import reader
    from core.renewal_rules import common_rules,evaluate_common,index_inputs,selection_inputs
    from core.research_runtime import identity
    seed,counts,models=inputs()
    item=models[mid]
    rules=common_rules()
    rule_ids=[fingerprint(r) for r in rules]
    totals={str(y):{rid:old.bucket() for rid in rule_ids} for y in RESEARCH_YEARS}
    race_ids=[]
    predictions={rid:[] for rid in rule_ids}
    cold=0
    started=perf_counter()
    runtime=identity(ROOT)
    def add(day,race,values):
        year=day[:4]
        n,_=lab.original_pool(race)
        names=values[0]
        picks=evaluate_common(*values,min(n-2,len(names)-2))
        race_ids.append(str(race["raceId"]))
        for key,pick in zip(rule_ids,picks,strict=True):
            predictions[key].append(validate_prediction(pick))
            old.add(totals[year][key],pick,race["result"])
    if item["structure"]["family"]=="expanded":
        days={d["date"]:d["races"] for y in RESEARCH_YEARS for d in lab.read_year(seed["sourceCommit"],y)}
        raw_reader=reader(ROOT,seed["rawCommit"])
        races=raw.eligible_races(days)
        scores=raw.walk_forward_index_scores(item["spec"]["config"],days,raw_reader)
        for (day,race,hs),entry in zip(races,scores,strict=True):
            if (entry["date"],entry["id"],entry["horses"])!=(day,race["raceId"],[int(h["no"]) for h in hs]):
                raise ValueError("index score/race mismatch")
            if entry["probabilities"] is None:
                # Before the first trained index model, use the existing
                # pre-race, untrained selection-score fallback. Unlike using
                # old stored picks, this still applies all eight common rules.
                cold+=1
                scored=lab.Model(("index",)).score(lab.features(day,race))["index"]
                values=selection_inputs(scored)
                if set(values[0])!=set(entry["horses"]):
                    raise ValueError("cold-start runners mismatch")
            else:
                values=index_inputs(hs,entry)
            add(day,race,values)
    else:
        family=item["structure"]["family"]
        for year in RESEARCH_YEARS:
            days=lab.read_year(seed["sourceCommit"],year)
            races=((d["date"],r) for d in days for r in d["races"] if not lab.excluded(r))
            scores=lab.walk_forward_scores(days,(family,),defaultdict(float))
            for (day,race),entry in zip(races,scores,strict=True):
                if (entry["date"],entry["id"])!=(day,race["raceId"]):
                    raise ValueError("selection score/race mismatch")
                add(day,race,selection_inputs(entry["scores"][family]))
    if len(race_ids)!=sum(counts.values()) or len(set(race_ids))!=len(race_ids):
        raise ValueError("incomplete or duplicate race evidence")
    for y,rows in totals.items():
        if any(row["n"]!=counts[y] for row in rows.values()):
            raise ValueError("incomplete annual rule coverage")
    payload={"version":VERSION,"model":item,"sourceCommit":seed["sourceCommit"],
             "rawCommit":seed["rawCommit"],"historicalFingerprint":seed["researchManifest"]["historicalFingerprint"],
             "runtime":runtime,"rules":rules,"ruleIds":rule_ids,"raceIds":race_ids,
             "predictions":predictions,"yearly":totals,"coldStartRaces":cold}
    key=fingerprint({k:payload[k] for k in ("version","model","sourceCommit","rawCommit","historicalFingerprint","runtime","rules")})
    wrapper={"key":key,"digest":fingerprint(payload),"payload":payload}
    hold()
    atomic_write_bytes(destination,gzip.compress(json.dumps(wrapper,separators=(",",":"),allow_nan=False).encode(),compresslevel=3,mtime=0))
    print("FULL RESEARCH EVIDENCE",mid,len(race_ids),len(rule_ids),"cold start",cold,"seconds",round(perf_counter()-started,2),flush=True)

def verify(directory):
    from core.renewal_rules import common_rules
    from core.research_runtime import identity
    seed,counts,models=inputs()
    runtime=identity(ROOT)
    rules=common_rules()
    rule_ids=[fingerprint(r) for r in rules]
    reference=None
    files=list(directory.rglob("*.json.gz"))
    if len(files)!=len(models):raise ValueError("incomplete model artifacts")
    seen=set()
    for path in sorted(files):
        wrapper=json.loads(gzip.decompress(path.read_bytes()))
        p=wrapper["payload"]
        mid=p["model"]["id"]
        if mid in seen or models.get(mid)!=p["model"]:raise ValueError("unexpected model evidence")
        seen.add(mid)
        if p["version"]!=VERSION or p["sourceCommit"]!=seed["sourceCommit"] or p["rawCommit"]!=seed["rawCommit"] or p["historicalFingerprint"]!=seed["researchManifest"]["historicalFingerprint"] or p["runtime"]!=runtime or p["rules"]!=rules or p["ruleIds"]!=rule_ids:
            raise ValueError("incompatible evidence provenance")
        key=fingerprint({k:p[k] for k in ("version","model","sourceCommit","rawCommit","historicalFingerprint","runtime","rules")})
        if wrapper["key"]!=key or wrapper["digest"]!=fingerprint(p):raise ValueError("evidence checksum mismatch")
        ids=p["raceIds"]
        if len(ids)!=sum(counts.values()) or len(set(ids))!=len(ids) or (reference is not None and ids!=reference):
            raise ValueError("model race coverage differs")
        reference=ids
        if set(p["predictions"])!=set(rule_ids) or any(len(v)!=len(ids) or any(len(x)<3 or len(x)!=len(set(x)) for x in v) for v in p["predictions"].values()):
            raise ValueError("incomplete or invalid prediction evidence")
        if set(p["yearly"])!=set(counts) or any(set(rows)!=set(rule_ids) or any(r["n"]!=counts[y] for r in rows.values()) for y,rows in p["yearly"].items()):
            raise ValueError("incomplete annual evidence")
    if seen!=set(models):raise ValueError("missing models")
    hold()
    print("VERIFIED ALL MODELS",len(seen),"RACES",len(reference),"RULES",len(rule_ids),flush=True)

def main():
    p=argparse.ArgumentParser()
    sub=p.add_subparsers(dest="command",required=True)
    sub.add_parser("matrix")
    e=sub.add_parser("evaluate");e.add_argument("model");e.add_argument("output",type=Path)
    v=sub.add_parser("verify");v.add_argument("directory",type=Path)
    args=p.parse_args()
    if args.command=="matrix":
        _,_,models=inputs()
        print("matrix="+json.dumps({"include":[{"model":k} for k in sorted(models)]},separators=(",",":")))
    elif args.command=="evaluate":evaluate(args.model,args.output)
    else:verify(args.directory)

if __name__=="__main__":main()
