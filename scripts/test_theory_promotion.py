"""Synthetic checks; never make real predictions or promote a live config."""
from theory_lab import evolve,choose,blend,genome,VERSION
from promotion_gate import paired,active_for,effective_date,adoption_status
from tempfile import TemporaryDirectory
from pathlib import Path
from settlement_rules import main_horse
from logic_lab import bucket
rows=[dict(horse_number=i,d3_win_prob=.25-.025*i,d3_top3_prob=.8-.08*i,d3_market_prob=.22-.025*i,
           d3_expected_payout_multiple=3.+i,d3_ev=.6+.1*i,direct_ev=.6+.1*i,distance_strength=.5,surface_dirt=0) for i in range(1,7)]
parents=[{"family":"index","main":"edge","second":.25,"other":0.,"delta":0,"danger":False}]
grid=evolve(1,3,parents)
assert grid==evolve(1,3,parents) and len(grid)==12
for spec in grid:
    p=choose(rows,{1},4,spec)
    assert main_horse(p)==p["axes"][0] and len(set(p["axes"]+p["opponents"]))==4+spec["delta"]
    assert not spec["danger"] or 1 not in p["axes"]+p["opponents"]
assert len(blend({k:rows for k in ("index","components","market")}))==6
def daily(w,t):
    return {**bucket(),"n":40,"win":w,"tri":t,"winStake":4000,"triStake":40000,"winCapped":w,"triCapped":t}
rows=[{"baseline":daily(3000,30000),"candidate":daily(3400,34000)} for _ in range(30)]
assert paired(rows)['intervals']['winROI']['lower']>0
cfg={"events":[{"effectiveDate":"2027-01-01","id":"new","spec":{},"event":"promote"}]}
assert active_for("2026-12-31",cfg)["id"]=="unified-d3-main-v1" and active_for("2027-01-01",cfg)["id"]=="new"
assert effective_date([{"date":"2099-01-01","races":[{}]}])=="2099-01-02"
print("PASS deterministic evolution, joint ticket contract, paired promotion gate, future-only activation")


candidate={"id":"new","spec":{"family":"index"}}
current={"id":"old","spec":None}
empty={"events":[]}
assert adoption_status(candidate,{"passed":True},current,empty,"2026-12-10")=="qualified"
assert adoption_status(candidate,{"passed":False},current,empty,"2026-12-10")=="not_qualified"
assert adoption_status({"id":"new","spec":{"family":"expanded"}},{"passed":True},current,empty,"2026-12-10")=="implementation_pending"
assert adoption_status(candidate,{"passed":True},candidate,empty,"2026-12-10")=="adopted"
assert adoption_status(candidate,{"passed":True},current,{"events":[{"event":"promote","id":"new","effectiveDate":"2026-12-01"}]},"2026-12-10")=="previously_adopted"
assert adoption_status(candidate,{"passed":True},current,{"events":[{"event":"promote","id":"new","effectiveDate":"2027-01-01"}]},"2026-12-10")=="pending"
print("PASS historical-only promotion, implementation guard and rollback protection")

# All-year scoring and the adoption gate use the same weighted score.
from promotion_gate import historical_gate
from unittest.mock import patch
from build_lab_dashboard import total_score
from types import SimpleNamespace
def perf(roi):
    return {"n":1,"win":roi*10,"tri":roi*10,"winStake":1000,"triStake":1000,
            "winCapped":roi*10,"triCapped":roi*10}
base={str(y):perf(80) for y in (2022,2023,2024,2025,2026)}
def theory(key,values):
    return {"id":key,"yearly":{y:perf(v) for y,v in zip(base,values)}}
candidate=theory("new",[90,90,90,85,85])
incumbent=theory("old",[85,85,85,82,82])
report={"checkYears":[2025,2026],"ranked":[candidate],"controls":{"old":incumbent}}
with patch("promotion_gate.lab",return_value=SimpleNamespace(round_dir=lambda report:None)),patch("build_lab_dashboard.baselines",return_value={y:__import__("build_lab_dashboard").totals(v) for y,v in base.items()}):
    result=historical_gate(candidate,report,{"id":"old"})
    assert result["passed"] and result["overallScore"]>result["incumbentScore"] and result["checkScore"]>=result["checkBaselineScore"]
    assert not historical_gate(theory("bad",[110,110,110,65,65]),report,{"id":"old"})["passed"]
    assert not historical_gate(candidate,report,{"id":"missing"})["passed"]
    assert historical_gate(candidate,report,{"id":"unified-d3-main-v1"})["incumbentScore"]==80
    assert not historical_gate(incumbent,{"checkYears":[2025,2026],"ranked":[incumbent],"controls":{"old":incumbent}},{"id":"old"})["checks"]["overallImprovement"]
print("PASS overall-score gate, same-round production comparison, validation and stability guards")

assert total_score({"yearly":{"2022":{"winStake":100,"triStake":200,"winROI":80,"triROI":120}}})==100
assert total_score({"yearly":{"2022":{"winStake":100,"triStake":200,"winROI":80,"triROI":120},"2023":{"winStake":300,"triStake":200,"winROI":100,"triROI":80}}})==97.5
print("PASS absolute arithmetic mean and stake-weighted period totals")
