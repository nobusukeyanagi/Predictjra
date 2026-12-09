"""Synthetic checks; never make real predictions or promote a live config."""
from theory_lab import evolve,choose,blend,genome,VERSION
from promotion_gate import paired,prospective_gate,active_for,effective_date,replacement_reason,trial_started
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
assert prospective_gate(paired(rows))
assert not prospective_gate(paired(rows[:29]))
assert not prospective_gate(paired([{"baseline":r["candidate"],"candidate":r["baseline"]} for r in rows]))
cfg={"events":[{"effectiveDate":"2027-01-01","id":"new","spec":{},"event":"promote"}]}
assert active_for("2026-12-31",cfg)["id"]=="unified-d3-main-v1" and active_for("2027-01-01",cfg)["id"]=="new"
assert effective_date([{"date":"2099-01-01","races":[{}]}])=="2099-01-02"
print("PASS deterministic evolution, joint ticket contract, paired promotion gate, future-only activation")

# A candidate may change before any frozen prediction; preserve exposed trials.
old={"id":"old","historical":{"passed":False}}
qualified={"id":"old","historical":{"passed":True}}
new={"id":"new"}
assert replacement_reason(old,new,{"passed":False},False)=="latest_before_start"
assert replacement_reason(old,new,{"passed":False},True) is None
assert replacement_reason(old,new,{"passed":True},True)=="qualified_challenger"
assert replacement_reason(qualified,new,{"passed":False},False) is None
assert replacement_reason(qualified,new,{"passed":True},False)=="latest_before_start"
assert replacement_reason(qualified,new,{"passed":True},True) is None
assert replacement_reason(old,{"id":"old"},{"passed":True},False)=="historical_qualified_before_start"
assert replacement_reason(old,{"id":"old"},{"passed":True},True) is None
with TemporaryDirectory() as directory:
    path=Path(directory)
    assert not trial_started(path,old)
    (path/"days").mkdir()
    (path/"days"/"2099-01-01.json").write_text("{}")
    assert trial_started(path,old)
assert trial_started(Path("/nonexistent"),{"looks":[{}]})
print("PASS pre-freeze candidate rotation and immutable prospective evidence protection")
