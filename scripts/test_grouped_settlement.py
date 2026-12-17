"""Verify grouped settlement on frozen real outcomes and ordered rule predictions."""
from pathlib import Path
from time import perf_counter
from unittest.mock import patch
import continuous_lab as lab
import logic_lab as old
import settlement_rules as settlement
from core.renewal_worker import settle_rule_picks
from core.renewal_envelope import read_envelope
from core.renewal_inference import replay

ROOT=Path(__file__).resolve().parents[1]

def main():
    base=ROOT/"data/history_cache/continuous_lab"
    plan=read_envelope(base/"renewal_sessions/300/plan.json.gz")
    report=lab.load(base/"rounds/300/report.json")
    winner=report["champion"]
    model=plan["tasks"][winner["modelId"]]["model"]
    rule=winner["spec"]["rule"]
    days=[d for d in lab.read_year(plan["sourceCommit"],2022) if lab.complete_day(d)][:25]
    picks=replay(model,rule,days)
    cases=[]
    for d in days:
        for r in d["races"]:
            if lab.excluded(r):continue
            p=picks[r["raceId"]]
            swapped={**p,"axes":list(reversed(p["axes"]))}
            reversed_opp={**p,"opponents":list(reversed(p["opponents"]))}
            cases.append(([p,swapped,reversed_opp,p,p,swapped]*2,r["result"]))
    assert len(cases)>300
    def run(group):
        totals=[old.bucket() for _ in range(12)]
        started=perf_counter()
        for ps,result in cases:
            if group:settle_rule_picks(ps,result,totals)
            else:
                for p,t in zip(ps,totals,strict=True):old.add(t,p,result)
        return totals,perf_counter()-started
    a,ta=run(False);b,tb=run(True)
    assert a==b
    with patch.object(settlement,"amounts",wraps=settlement.amounts) as amounts:
        ps,result=cases[0]
        settle_rule_picks(ps,result,[old.bucket() for _ in ps])
        assert amounts.call_count==len({(tuple(p["axes"]),tuple(p["opponents"])) for p in ps})
    print("PASS grouped settlement exact",len(cases),"races",round(ta,3),round(tb,3),flush=True)
    if tb>=ta:raise RuntimeError("No measured duplicate settlement speedup")
if __name__=="__main__":main()
