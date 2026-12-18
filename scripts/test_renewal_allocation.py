"""Allocation cutover checks using previous canonical evidence and deterministic test distances."""
from pathlib import Path
from unittest.mock import patch
from core.renewal_envelope import read_envelope
from core.renewal_layout import ROLES
from core.renewal_generation import model_id,generate
from core.renewal_rule_policy import generate_bank,rule_id,select_parents
from core.renewal_rule_round_v2 import build_layout
from core.renewal_operational_v2 import make_plan,validate_plan
from core.renewal_allocation import next_sources
from core.renewal_rule_state_v2 import inputs
from core.json_io import read_json
root=Path(__file__).resolve().parents[1]
store=root/"data/history_cache/continuous_lab"
n=365  # fixed pre-expansion fixture: never follow the advancing state
boundary=read_envelope(store/"renewal_sessions"/str(n-1)/"boundary.json.gz")
state=boundary["ruleState"]
prior=inputs(state,n)
parents=boundary["parents"]
cultivation,ranked=next_sources(n,parents,prior["previous"],boundary)
occupied={model_id(p) for role in ROLES for p in parents[role]}
assert len(cultivation)<=2 and not occupied.intersection(map(model_id,cultivation))
assert all(p["group"] in ("cultivate","explore") for p in cultivation)
assert len(ranked)==6 and len(set(map(rule_id,ranked)))==6
def distance(a,b,stage):return float(rule_id(a)!=rule_id(b))
bank=generate_bank(n,prior["parents"],prior["previous"],distance,ranked=ranked)
assert [(r["group"],r["role"]) for r in bank]==[(g,str(i+1)) for g,count in (("maintain",2),("improve",6),("explore",4)) for i in range(count)]
assert [r["id"] for r in bank[:2]]==list(map(rule_id,ranked[:2]))
assert [r["parentRuleId"] for r in bank[2:8]]==list(map(rule_id,ranked))
assert not set(map(rule_id,prior["previous"])).intersection(r["id"] for r in bank[2:])
for k in range(len(cultivation)+1):
    models=generate(n,parents,models_only=True,cultivation=cultivation[:k])
    layout=build_layout(n,models,bank,single=True)
    assert [t["number"] for m in layout["models"] for t in m["theories"]]==list(range(1,109))
    assert layout["categoryCounts"]=={"maintain":36,"improve":36,"cultivate":12*k,"explore":12*(3-k)}
    assert [m["parentId"] for m in models[6:6+k]]==[p["id"] for p in cultivation[:k]]
with patch("core.renewal_operational_v2.actual_bank",return_value=(bank,{})):
    plan=make_plan(n,parents,rule_state=state,source_commit="test",raw_commit="test",years=list(range(2020,2027)),runtime={},incumbent_event={},root=root,cache=root/".ci-renewal-cache",retired=boundary["retired"],allocation_previous=boundary)
    validate_plan(plan)
    assert len(plan["tasks"])==9 and plan["rankedRuleIds"]==list(map(rule_id,ranked))
results={r["id"]:{str(i):{str(y):{"win":100*(j+1),"tri":100*(j+1),"winStake":100,"triStake":100} for y in range(2020,2025)} for i in range(9)} for j,r in enumerate(bank)}
selection=select_parents(bank,results,{},lambda a,b:float(rule_id(a)!=rule_id(b)),ranked=True)
assert selection["rankedRuleIds"]==[r["id"] for r in reversed(bank[-6:])]
print("PASS allocation: ranked sources, variable models, 108 numbers, two parent replacements")
