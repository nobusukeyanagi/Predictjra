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

# Check-period score and strict per-year mean-score majorities; no ROI floor.
from promotion_gate import historical_gate
from unittest.mock import patch
from build_lab_dashboard import total_score,totals
from types import SimpleNamespace
def perf(win,tri=None):
    tri=win if tri is None else tri
    return {"n":1,"win":win*10,"tri":tri*10,"winStake":1000,"triStake":1000,
            "winCapped":win*10,"triCapped":tri*10}
base={str(y):perf(80) for y in (2022,2023,2024,2025,2026)}
def theory(key,values):
    return {"id":key,"yearly":{y:perf(*v) if isinstance(v,tuple) else perf(v) for y,v in zip(base,values)}}
candidate=theory("new",[90,90,90,85,85])
incumbent=theory("old",[85,85,85,82,82])
report={"developmentYears":[2022,2023,2024],"checkYears":[2025,2026],"ranked":[candidate],"controls":{"old":incumbent}}
with patch("promotion_gate.lab",return_value=SimpleNamespace(round_dir=lambda report:None)),patch("build_lab_dashboard.baselines",return_value={y:totals(v) for y,v in base.items()}):
    def gate(c,who="old"):return historical_gate(c,report,{"id":who})
    result=gate(candidate)
    assert result["passed"] and result["researchMajority"]==2 and result["checkMajority"]==2 and result["researchWins"]==3 and result["checkWins"]==2
    assert gate(theory("boundary",[80,90,90,85,85]))["passed"]
    assert not gate(theory("two",[120,120,85,82,82]))["checks"]["checkMajority"]
    assert not gate(theory("one-check-year",[120,120,120,120,82]))["checks"]["checkMajority"]
    assert gate(theory("one-check-year",[120,120,120,120,82]))["checks"]["checkImprovement"]
    assert gate(theory("both-check-years",[80,80,80,90,90]))["checks"]["checkMajority"]
    assert not gate(theory("check-only",[85,85,85,100,100]))["checks"]["researchMajority"]
    assert gate(theory("mixed",[(80,100),(100,80),85,90,90]))["checks"]["researchMajority"]
    assert gate(theory("low-win",[(79,120),90,90,90,90]))["passed"]
    assert gate(theory("low-tri",[(120,79),90,90,90,90]))["passed"]
    assert gate(theory("mixed-tickets",[(100,85),(100,85),(100,85),(100,100),(100,100)]))["checks"]["checkMajority"]
    assert not gate(candidate,"missing")["passed"]
    assert gate(candidate,"unified-d3-main-v1")["incumbentScore"]==80
    assert not gate(incumbent)["checks"]["checkImprovement"]
    assert not gate(theory("research-only",[120,120,120,80,80]))["checks"]["checkImprovement"]
    assert gate(theory("check-only",[80,80,80,85,85]))["checks"]["checkImprovement"]
    assert not gate(theory("incomplete",[90,90]))["passed"]
    assert result["researchScore"]==90 and result["incumbentResearchScore"]==85
    assert gate(theory("research-tie",[85,85,85,90,90]))["checks"]["researchImprovement"] is False
    weak=gate(theory("research-majority-only",[86,86,60,90,90]))
    assert weak["checks"]["researchMajority"] and not weak["checks"]["researchImprovement"] and not weak["passed"]
    assert set(result["checks"])=={"researchImprovement","checkImprovement","researchMajority","checkMajority"}
print("PASS four adoption conditions, strict majority, check-period gate and missing comparator guards")

assert total_score({"yearly":{"2022":{"winStake":100,"triStake":200,"winROI":80,"triROI":120}}})==100
assert total_score({"yearly":{"2022":{"winStake":100,"triStake":200,"winROI":80,"triROI":120},"2023":{"winStake":300,"triStake":200,"winROI":100,"triROI":80}}})==97.5
print("PASS absolute arithmetic mean and stake-weighted period totals")
