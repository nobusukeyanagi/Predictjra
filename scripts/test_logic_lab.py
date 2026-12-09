#!/usr/bin/env python3
from logic_lab import GRID,choose,bucket,add,features
from settlement_rules import main_horse
rows=[dict(horse_number=i,_total=90-i,_recent=90-i,d3_win_prob=.23-.02*i,
           d3_top3_prob=.75-.05*i,d3_market_prob=.20-.02*i,d3_ev=.6+.1*i) for i in range(1,7)]
for spec in GRID:
    p=choose(rows,{1},3,spec)
    assert main_horse(p)==p["axes"][0] and len(p["opponents"])==1
    if spec["danger"]: assert 1 not in p["axes"]+p["opponents"]
    else: assert not p["excluded"]
    a,b=p["axes"];c=p["opponents"][0]
    t=bucket()
    add(t,p,{"places":[[a],[b],[c]],"winPayouts":[{"horses":[a],"payout":300}],"trifectas":[{"horses":[a,b,c],"payout":1200}]})
    assert t["win"]==300 and t["tri"]==1200 and t["triStake"]==600
print("PASS all 72 candidate role and settlement contracts")
