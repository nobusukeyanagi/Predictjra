"""Read-only preparation, then separate five-year parent re-evaluation.

Never create a canonical round plan or modify production/adoption history.
"""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import continuous_lab as lab
import research_period as period
import research_maintenance
from core.policy import BASE_RESEARCH_YEARS
from core.research_generation import select_nine_parents,NINE_PARENT_VERSION
from core.index_score_cache import effective_model_config
from core.parent_index import collect
from core.json_io import read_json,write_json

SEED="parent_period_seed.json"
YEARS=list(range(2020,2025))
PREVIOUS=list(BASE_RESEARCH_YEARS)

def identity(spec):
    if spec.get("family")=="expanded":
        return lab.sha(effective_model_config(spec["config"]))
    return lab.theory.effective_identifier(spec)

def shortlist(root,store):
    # Only research-period evaluations determine the shortlist. Choose the
    # previous nine parents and nine distinct alternatives per family.
    paths=sorted((store/"rounds").glob("*/report.json"))
    pools,_=collect(root,paths,PREVIOUS,PREVIOUS,lab.load,lab.spec_id,{}, {})
    chosen={}
    for family,entries in pools.items():
        first=select_nine_parents(entries,identity,presorted=True)
        used={identity(e["spec"]) for e in first}
        second=select_nine_parents([e for e in entries if identity(e["spec"]) not in used],identity,presorted=True)
        rows=first+second
        if len(first)!=9 or len(second)!=9 or len({identity(e["spec"]) for e in rows})!=18:
            raise ValueError("Insufficient distinct historical parent candidates: "+family)
        for e in rows:
            if e["id"]!=lab.spec_id(e["spec"]) or e["id"] in chosen:
                raise ValueError("Invalid or duplicate candidate")
            chosen[e["id"]]=e
        print("PARENT SHORTLIST",family,len(rows),flush=True)
    if len(chosen)!=36:raise ValueError("Expected 36 parent candidates")
    return chosen

def seed_for(store,state,required=False):
    report=read_json(store/SEED,{})
    valid=(report.get("seedPolicy")=="five-year-parent-v1"
           and report.get("developmentYears")==YEARS
           and report.get("candidateCount")==36
           and len(report.get("ranked",[]))==36
           and report.get("researchManifest",{}).get("historicalFingerprint")==state.get("historicalFingerprint")
           and all(set(map(int,r.get("yearly",{})))>=set(YEARS)
                   and set(map(int,r.get("predictionFingerprints",{})))>=set(YEARS)
                   for r in report.get("ranked",[])))
    if required and not valid:
        raise RuntimeError("Five-year parent re-evaluation not verified; retain research hold")
    return report if valid else None

def verify_acquisition():
    # Check actual checkpoints rather than counting scheduled race IDs.
    from research_extension import validate_calendar,BASE
    from core.race_data_coverage import csv_rows
    for year in period.EXTENSION_YEARS:
        folder=BASE/str(year)
        calendar=read_json(folder/"calendar.json")
        validate_calendar(calendar,year)
        acquired=0;missing=[]
        for day,ids in sorted(calendar.items()):
            pairs=read_json(folder/"pairs"/(day+".json"),{})
            if set(pairs)-set(ids):raise ValueError("Unexpected stored race: "+day)
            for rid in ids:
                if rid not in pairs:
                    missing.append(rid);continue
                pair=pairs[rid]
                rows=csv_rows(pair["result"])
                if not rows or any(r["date"]!=day or r["race_id"]!=rid for r in rows.values()):
                    raise ValueError("Stored result identity mismatch: "+rid)
                if not pair.get("source") or not pair.get("payout"):
                    raise ValueError("Missing result provenance or payout: "+rid)
                acquired+=1
        print("REBUILD INPUT CHECK",year,acquired,"missing",missing,flush=True)
    prior=read_json(BASE/"prior"/"coverage.json",{})
    print("PRIOR GATE", {k:v for k,v in prior.items() if k!="files"},flush=True)

def evaluate_seed(chosen,state,root,store):
    import promotion_gate as gate
    from integrated_research import advance_expanded
    from core.research_generation import temporal_profile,prediction_key
    from core.research_metrics import research_score
    # The new period must already be verified as a unit. Prior warm-up is
    # deliberately not an evaluated year.
    if set(period.ready_years(root))!={2020,2021}:
        raise ValueError("Both extension years must be activated before final re-evaluation")
    prepared=lab.prepare_round(state,lab.live_data())
    if [y for y in prepared["years"] if y<2025]!=YEARS:
        raise ValueError("Unexpected research period")
    if seed_for(store,prepared):
        print("PARENT RE-EVALUATION ALREADY VERIFIED",flush=True)
        return
    # Fail early on every archived settlement, before fitting any model.
    import update_races as legacy
    for year in prepared["years"]:
        count=0
        for day in lab.read_year(prepared["sourceCommit"],year):
            for race in day["races"]:
                if race.get("result"):
                    legacy.validate_result_payload(race["result"],race["raceId"])
                    count+=1
        print("SETTLEMENT VALIDATION PASS",year,count,flush=True)
    cfg=gate.config()
    events=[gate.comparison_incumbent(cfg),gate.active_for(gate.today(),cfg)]
    # Keep shortlist identities; evaluate the incumbent with frozen inference.
    specs={k:e["spec"] for k,e in chosen.items()}
    categories={k:e["category"] for k,e in chosen.items()}
    controls={}
    for event in events:
        if event.get("spec") and event["id"] not in specs:
            specs[event["id"]]=event["spec"]
            controls[event["id"]]=event
    # The adopted theory must always be evaluated with its frozen runtime.
    # If its ID is a candidate, evaluate it through the adopted control path,
    # then put the evaluated record back into the shortlist (not a promotion).
    for event in events:
        if event.get("spec") and event["id"] in chosen:
            controls[event["id"]]=event
    p={"version":lab.VERSION,"sourceCommit":prepared["sourceCommit"],"rawCommit":prepared["researchManifest"]["codeCommit"],
       "round":0,"specs":specs,"categories":categories,"origins":{k:"period-recheck" for k in chosen},
       "controls":list(controls),"controlEvents":{k:e for k,e in controls.items() if e.get("runtimeManifest")},
       "generationPolicy":NINE_PARENT_VERSION,
       "researchManifest":{**prepared["researchManifest"],"historicalFingerprint":prepared["historicalFingerprint"],
                            "years":prepared["years"],"specFingerprint":lab.sha(specs)}}
    # No canonical round number, directory, or history is consumed.
    original_state=lab.STATE.read_bytes()
    original_prod=gate.CONFIG.read_bytes()
    with TemporaryDirectory(prefix="predictjra-parent-recheck-") as d:
        work=Path(d);directory=work/"evaluation";directory.mkdir()
        trial={**prepared,"round":0,"reports":[]}
        # Redirect annual and model checkpoints to disposable storage.
        with patch.object(lab,"STORE",work),patch.object(lab,"STATE",work/"state.json"),patch.object(lab,"round_dir",return_value=directory),patch.object(lab,"ROOT",root):
            for y in trial["years"]:
                lab.evaluate(trial,p,y)
            assert advance_expanded(trial,p,lab.read_year,root,directory)
            # Compose the records from the same shared merge functions.
            import logic_lab as old
            from integrated_research import merge_results
            from core.adopted_controls import merge_controls
            reports={y:lab.load(directory/f"{y}.json") for y in trial["years"]}
            merge_results(trial,p,reports,lab.read_year,old,root,directory)
            expanded=lab.load(directory/"expanded.json",{})
            evidence=expanded.get("predictionFingerprints",{})
            merge_controls(root,trial,p,reports,lab.read_year,old,directory,evidence)
            def aggregate(k,years):
                total=old.bucket()
                for y in years:
                    for name,v in reports[y]["totals"][k].items():total[name]+=v
                return {**total,**old.ratios(total)}
            dev=YEARS;check=[y for y in trial["years"] if y>=2025]
            records={}
            for k,spec in specs.items():
                yearly={str(y):{**reports[y]["totals"][k],**old.ratios(reports[y]["totals"][k])} for y in trial["years"]}
                fp=evidence.get(k,{}) if spec["family"]=="expanded" else {str(y):reports[y]["predictionFingerprints"][k] for y in trial["years"]}
                if set(fp)!=set(yearly) or not all(fp.values()):
                    raise ValueError("Incomplete five-year prediction evidence: "+k)
                if any(yearly[str(y)]["n"]!=reports[y]["totals"]["baseline"]["n"] for y in trial["years"]):
                    raise ValueError("Race coverage mismatch: "+k)
                row={"id":k,"spec":spec,"category":categories.get(k),"origin":"period-recheck",
                     "yearly":yearly,"development":aggregate(k,dev),"check":aggregate(k,check),"predictionFingerprints":fp}
                row["score"]=research_score(row)
                samples=expanded.get("predictionSamples",{}).get(k,{}) if spec["family"]=="expanded" else {str(y):reports[y].get("predictionSamples",{}).get(k,"") for y in dev}
                if samples and all(samples.get(str(y)) for y in dev):row["researchPredictionSample"]=samples
                records[k]=row
            ranked=sorted((records[k] for k in chosen),key=lambda r:(-r["score"],r["id"]))
            for family in ("selection","index"):
                entries=[{"id":r["id"],"spec":r["spec"],"category":r["category"],"score":r["score"],
                          "temporal":temporal_profile(r,dev),"snapshot":prepared["historicalFingerprint"],
                          "predictionKey":prediction_key(r,dev),"sample":r.get("researchPredictionSample")}
                         for r in ranked if (r["spec"]["family"]=="expanded")== (family=="index")]
                assert len(select_nine_parents(entries,identity))==9
            report={"seedPolicy":"five-year-parent-v1","sourceCommit":p["sourceCommit"],"rawCommit":p["rawCommit"],
                    "developmentYears":dev,"checkYears":check,"researchManifest":p["researchManifest"],
                    "candidateCount":len(ranked),"ranked":ranked,"controls":{k:records[k] for k in controls},
                    "productionPromoted":False}
    assert lab.STATE.read_bytes()==original_state and gate.CONFIG.read_bytes()==original_prod
    assert not (store/"rounds"/str(state["round"])/"plan.json").exists()
    assert not (store/"rounds"/str(state["round"])/"report.json").exists()
    write_json(store/SEED,report)
    assert seed_for(store,prepared,required=True)
    print("FIVE YEAR PARENT RE-EVALUATION VERIFIED",len(ranked),flush=True)

def main():
    p=argparse.ArgumentParser();p.add_argument("--evaluate",action="store_true");args=p.parse_args()
    state=lab.state();root=lab.ROOT;store=lab.STORE
    boundary=research_maintenance.pause_after(root)
    assert boundary==200 and state["round"]==boundary+1 and research_maintenance.paused(state,root)
    assert not (store/"rounds"/str(state["round"])/"plan.json").exists()
    assert not (store/"rounds"/str(state["round"])/"report.json").exists()
    verify_acquisition()
    chosen=shortlist(root,store)
    if args.evaluate and set(period.ready_years(root))=={2020,2021}:
        evaluate_seed(chosen,state,root,store)
    else:
        print("PREFLIGHT VERIFIED; final evaluation waits for verified five-year data",flush=True)

if __name__=="__main__":main()
