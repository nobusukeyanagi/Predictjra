#!/usr/bin/env python3
from continuous_lab import fixed_grid,choose,features,MAX_ROUNDS,component_features
from settlement_rules import main_horse
rows=[dict(horse_number=i,_total=90-i,_recent=90-i,_field=6,_rank=i,_expected_popularity=i,
           _today=80,_legacy_ev=50,d3_win_prob=.25-.025*i,d3_top3_prob=.8-.08*i,
           d3_market_prob=.22-.025*i,d3_ev=.6+.1*i,d3_edge=1.,d3_payout_ev=1.,direct_ev=.6+.1*i,
           current_run=.7,current_flow=.7,current_power=.7,today_index=.7,recent_index=.7) for i in range(1,7)]
for n in range(MAX_ROUNDS):
    for spec in fixed_grid(n):
        p=choose(rows,{1},4,spec)
        assert main_horse(p)==p["axes"][0]
        assert len(set(p["axes"]+p["opponents"]))==len(p["axes"]+p["opponents"])
        assert len(p["axes"]+p["opponents"])==4+spec["delta"]
        assert (1 not in p["axes"]+p["opponents"]) if spec["danger"] else not p["excluded"]
r={"raceId":"202601010101","horseCount":5,"prediction":{"axes":[1,2],"opponents":[3],"excluded":[4]},"danger":[4],
   "result":{"places":[[1],[2],[3]],"winPayouts":[{"horses":[1],"payout":300}]},
   "modelMeta":{"nonStarters":[5],"indexDetail":{"horses":[{"no":i,"recent":["50/60/70"],"total":80-i,"rank":i,"expectedPopularity":i} for i in range(1,6)]}}}
pre=features("2026-01-04",r)
assert len(pre)==5 and not any(x["is_winner"] or x["win_payout"] for x in pre)
assert len(pre[0]["components"])==29 and len(pre[0]["market"])==6
print("PASS continuous research grids, betting contract, and strict target-result isolation")

# Exercise generation rollover and same-snapshot deduplication without real race data.
import continuous_lab as lab
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
with TemporaryDirectory() as directory:
    root=Path(directory);store=root/"lab"
    prior={"epoch":1,"round":lab.MAX_ROUNDS,"sourceCommit":"frozen",
           "fingerprint":"unchanged","years":[2022,2023,2024,2025],"reports":[]}
    with patch.object(lab,"ROOT",root),patch.object(lab,"STORE",store),patch.object(lab,"fingerprint",return_value="unchanged"),patch.object(lab,"head",return_value="fresh"):
        next_state=lab.start_epoch(prior,[])
        assert next_state["epoch"]==2 and next_state["round"]==0
        assert next_state["sameSnapshot"] and next_state["sourceCommit"]=="frozen"
        first=lab.plan(next_state)
        assert len(first["specs"])>=36
        assert lab.plan(next_state)==first
        next_state["round"]=1
        second=lab.plan(next_state)
        assert not set(first["specs"])&set(second["specs"])
        assert lab.active()
        with patch.object(lab,"fingerprint",return_value="changed"):
            fresh=lab.start_epoch(prior,[])
            assert not fresh["sameSnapshot"] and fresh["sourceCommit"]=="fresh"
print("PASS continuous generation rollover and unique candidate plans")
