"""Real artifact -> canonical report -> public dashboard, in isolation only."""
import argparse,json,tempfile
from pathlib import Path
from unittest.mock import patch
from core.renewal_envelope import read_envelope
from core.renewal_report import prepare_records
from core.research_metrics import ranked_for_research
from prepare_renewal_evidence import hold,inputs,ROOT,STORE
import continuous_lab as lab
import logic_lab as old
import build_lab_dashboard as dashboard
import promotion_gate as gate

def main():
    p=argparse.ArgumentParser()
    for key in ("plan","boundary","proof"):p.add_argument(key,type=Path)
    a=p.parse_args();hold()
    plan,boundary,proof=[read_envelope(x) for x in (a.plan,a.boundary,a.proof)]
    seed,_,_=inputs()
    assert plan["round"]==204 and plan["sourceCommit"]==seed["sourceCommit"] and plan["rawCommit"]==seed["rawCommit"]
    incumbent=seed["controls"][boundary["adoption"]["incumbentId"]]
    baseline={}
    for y in plan["years"]:
        totals=old.bucket()
        for d in lab.read_year(plan["sourceCommit"],y):
            for r in d["races"]:
                if lab.excluded(r):continue
                original=(r.get("modelMeta") or {}).get("labProduction",{}).get("originalPrediction") or r["prediction"]
                old.add(totals,original,r["result"])
        baseline[str(y)]=totals
    public_plan,report=prepare_records(plan,boundary,incumbent,baseline,proof)
    assert ranked_for_research(report)[0]["id"]==boundary["selected"]["id"]
    hist=gate.historical_gate(report["champion"],report,{"id":incumbent["id"]})
    assert hist["checks"]==boundary["adoption"]["checks"]
    assert hist["passed"]==boundary["adoption"]["qualified"]
    assert set(dashboard.category_check_medians(report,public_plan))=={"maintain","improve","explore"}
    assert all(v is not None for v in dashboard.category_check_medians(report,public_plan).values())
    assert len(dashboard.theory_numbers(204,public_plan))==108
    assert set(dashboard.baselines(report,Path("/nonexistent")))==set(baseline)
    # Isolate all synthetic canonical files; never touch the real R201 path.
    with tempfile.TemporaryDirectory() as tmp:
        store=Path(tmp)
        for name in ("parent_period_seed.json","renewal_initial_parents.json","promotion","elite_pools.json"):
            (store/name).symlink_to(STORE/name,target_is_directory=(STORE/name).is_dir())
        (store/"rounds").mkdir()
        for path in (STORE/"rounds").iterdir():
            (store/"rounds"/path.name).symlink_to(path,target_is_directory=True)
        rp=store/"rounds"/"204";rp.mkdir()
        for path,obj in ((rp/"plan.json",public_plan),(rp/"report.json",report),(store/"latest.json",report),
                         (store/"state.json",{"round":205,"years":plan["years"]})):
            path.write_text(json.dumps(obj),encoding="utf-8")
        with patch.object(dashboard,"STORE",store):
            d=dashboard.build()
        c=d["comparison"]
        assert c["label"]=="ラウンド204" and len(c["candidates"])==108
        assert c["researchYears"]==list(range(2020,2025))
        assert all(set(x["yearly"])==set(map(str,plan["years"])) for x in c["candidates"])
        assert c["adopted"]["sameSnapshot"] and c["adopted"]["id"]==incumbent["id"]
        assert d["history"][-1]["round"]==204 and all(v is not None for v in d["history"][-1]["categoryCheckMedians"].values())
        assert d["history"][-1]["adoptionStatus"] is None
        assert d["production"]["events"][-1]["id"]==incumbent["id"]
    hold()
    print("PASS real 108-theory report, gate parity, five-year dashboard, new category medians; no production writes")
if __name__=="__main__":main()
