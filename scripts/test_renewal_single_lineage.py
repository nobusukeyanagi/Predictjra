"""Check the actual confirmed R280 boundary and single-lineage invariants."""
from pathlib import Path
from copy import deepcopy
from core.renewal_envelope import read_envelope
from core.renewal_layout import ROLES,active_slot,update_heat_parents,parent_slot_count
from core.renewal_operational_v2 import single_inputs,next_inputs
from core.renewal_rule_state_v2 import validate_state,inputs
from core.renewal_generation import generate,model_id
from core.renewal_rule_round_v2 import build_layout
from core.renewal_rule_boundary_v2 import make_tasks
root=Path(__file__).resolve().parents[1]
store=root/"data/history_cache/continuous_lab"
before=read_envelope(store/"renewal_sessions/280/boundary.json.gz")
old=next_inputs(281,before)
a=single_inputs(old,281,281)
assert parent_slot_count(a["parents"])==1
assert a["parents"]=={r:[old["parents"][r][0]] for r in ROLES}
assert a["retired"]=={"A":old["retired"]["A"]}
assert a["rule_state"]["heats"]=={"A":old["rule_state"]["heats"]["A"]}
assert inputs(a["rule_state"],281)["parents"]==old["rule_state"]["heats"]["A"]["parentRules"]
assert set(old["rule_state"]["heats"])==set("ABC")
for n in (281,282,283,284):
    assert active_slot(n,a["parents"])==0
    models=generate(n,a["parents"],models_only=True,retired=a["retired"])
    assert len(models)==9
    assert [m["modelIdentity"] for m in models[:3]]==[model_id(a["parents"][r][0]) for r in ROLES]
    assert all(m["parentSlot"]==0 for m in models[:6]) and all(m["parentId"] is None for m in models[6:])
    # Use previous real A bank as a fixture only; production generates a new bank.
    bank=a["rule_state"]["heats"]["A"]["previousBank"]
    layout=build_layout(n,models,bank,single=True)
    tasks,refs=make_tasks(layout,a["parents"])
    assert layout["heat"]=="A" and layout["theoryCount"]==108 and len(tasks)==9 and len(refs)==3
    assert all(task["candidate"] for task in tasks.values())
    assert all(len(t["theories"])>=12 for t in tasks.values())
    pool=deepcopy(a["parents"])
    result=update_heat_parents(n,pool,[],model_id,lambda x:x["researchScore"],lambda x,y:0.5)
    assert result==pool
assert validate_state(a["rule_state"])==a["rule_state"]
assert single_inputs(a,281,281)==a
try:single_inputs(old,282,281)
except ValueError:pass
else:raise AssertionError("late cutover accepted")
print("PASS actual R280 boundary -> A only, 9 workers / 108 candidates, A retained for every round")
