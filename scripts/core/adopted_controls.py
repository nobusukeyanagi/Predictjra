"""Re-evaluate the adopted implementation on the exact research input."""
from core.prediction_fingerprint import PredictionFingerprint

def merge_controls(root,state,plan,reports,read_year,old,directory,expanded_evidence):
    from core.adopted_runtime import replay
    from core.json_io import read_json,write_json
    from production_replay import prediction_digest
    events=plan.get("controlEvents",{})
    if not events:return
    years=state["years"]
    annual={y:read_year(plan["sourceCommit"],y) for y in years}
    days=[d for y in years for d in annual[y]]
    for key,event in events.items():
        if event["id"]!=key or event["spec"]!=plan["specs"][key]:
            raise ValueError("Adopted control specification mismatch")
        identity=prediction_digest([plan["sourceCommit"],plan.get("rawCommit"),years,event])
        path=directory/("control-"+key+".json")
        saved=read_json(path,{})
        if saved.get("identity")!=identity or saved.get("digest")!=prediction_digest(saved.get("years")):
            picks=replay(root,event,days,raw_commit=plan.get("rawCommit"))
            rows={}
            for y in years:
                totals=old.bucket();fingerprint=PredictionFingerprint()
                for d in annual[y]:
                    for r in d["races"]:
                        if old.excluded(r):continue
                        pick=picks[r["raceId"]]
                        old.add(totals,pick,r["result"])
                        fingerprint.add(d["date"],r["raceId"],pick)
                if totals["n"]!=reports[y]["totals"]["baseline"]["n"]:
                    raise ValueError("Incomplete adopted control")
                rows[str(y)]={"totals":totals,"fingerprint":fingerprint.value()}
            saved={"identity":identity,"years":rows,"digest":prediction_digest(rows)}
            write_json(path,saved)
        for y in years:
            row=saved["years"][str(y)]
            if row["totals"]["n"]!=reports[y]["totals"]["baseline"]["n"]:
                raise ValueError("Adopted control coverage mismatch")
            reports[y]["totals"][key]=row["totals"]
            reports[y].setdefault("predictionFingerprints",{})[key]=row["fingerprint"]
        if event["spec"]["family"]=="expanded":
            expanded_evidence[key]={y:v["fingerprint"] for y,v in saved["years"].items()}
