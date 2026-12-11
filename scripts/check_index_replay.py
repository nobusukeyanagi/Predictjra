"""Real archived index reconstruction and public-format settlement drill.

Run only in maintenance. No event registration, canonical data writes or
publication. Compare one archived model/policy across every archived year.
"""
from copy import deepcopy
import json
import continuous_lab as lab
import raw_racing_research as raw
from core.frozen_raw_days import reader
from core.prediction_fingerprint import PredictionFingerprint
from index_shadow import replay_completed
from production_replay import apply_prediction, verify_research_totals
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch
import production_replay as projection

def main():
    directory=lab.STORE/"rounds/165"
    plan=lab.load(directory/"plan.json")
    records=lab.load(directory/"expanded.json")["records"]
    key,spec=next((k,s) for k,s in plan["specs"].items() if s.get("family")=="expanded" and s["config"].get("source")=="raw")
    years=sorted(map(int,records[key]))
    annual={y:lab.read_year(plan["sourceCommit"],y) for y in years}
    days={d["date"]:d["races"] for y in years for d in annual[y]}
    raw_day=reader(lab.ROOT,plan["rawCommit"])
    fingerprints={str(y):PredictionFingerprint() for y in years}
    def observe(i,day,rid,pick):
        fingerprints[day[:4]].add(day,rid,pick)
    result=raw.evaluate_config(spec["config"],[spec["policy"]],days=days,read_day=raw_day,prediction_sink=observe)[0]
    assert result["years"]==records[key]
    picks=replay_completed(spec,days,raw_day)
    count=0
    for year,year_days in annual.items():
        expected=records[key][str(year)]["raw_probability"]
        verify_research_totals(year_days,picks,expected)
        digest=PredictionFingerprint()
        public=lab.old.bucket()
        for d in year_days:
            for race in d["races"]:
                if lab.excluded(race):continue
                pick=picks[race["raceId"]]
                digest.add(d["date"],race["raceId"],pick)
                projected=deepcopy(race)
                apply_prediction(projected,pick,{"id":key,"eventId":"test-only","theoryNumber":"R165-test"})
                assert projected["prediction"]==pick and projected["winMain"]==pick["axes"][0]
                assert projected["result"]==race["result"]
                lab.old.add(public,projected["prediction"],projected["result"])
                assert projected["winReturn"]==lab.old.settlement.amounts(pick,race["result"])[1]
                assert projected["payout"]==lab.old.settlement.amounts(pick,race["result"])[2]
                count+=1
        assert digest.value()==fingerprints[str(year)].value()
        assert all(public[k]==expected[k] for k in public)
    assert count==len(picks)
    # Actual adoption-evidence verification, with a synthetic event in a
    # temporary cache. The real 165 report has no stored prediction fingerprint;
    # the independent research run above supplies a comparison for this drill.
    event={"id":key,"event":"promote","eventId":"d"*16,"spec":spec,
           "reason":{"round":165,"sourceCommit":plan["sourceCommit"]}}
    with TemporaryDirectory() as temp,patch.object(projection,"CACHE",Path(temp)):
        verified=projection.verify_adoption(event,[event])
        assert verified["rawCommit"]==plan["rawCommit"]
        assert all(verified["years"][str(y)]=={k:records[key][str(y)]["raw_probability"][k] for k in lab.old.bucket()} for y in years)
        assert projection.verify_adoption(event,[event])==verified
    print("INDEX REPLAY DRILL",json.dumps({"round":165,"years":years,"predictedRaces":count,"annualSettlementEqual":True,"perRaceFingerprintsEqual":True,"publicProjectionEqual":True,"adoptionEvidenceEqual":True,"published":False}),flush=True)

if __name__=="__main__":
    main()
