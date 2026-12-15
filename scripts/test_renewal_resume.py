"""Read-only regression for the R208 generation failure and eight-rule migration."""
from pathlib import Path
from core.renewal_envelope import read_envelope
from core.renewal_generation import generate,model_id,theory_id,mutate_rule
from core.renewal_session import prepare_inputs
from core.renewal_rules import common_rules
import random
root=Path(__file__).resolve().parents[1]
store=root/"data/history_cache/continuous_lab/renewal_sessions"
previous=store/"207"/"boundary.json.gz"
if previous.exists():
    boundary=read_envelope(previous)
    args=prepare_inputs(208,None,boundary)
    assert len(args["updated"])==8 and args["updated"]==common_rules(boundary["commonReview"]["updated"])
    seen_models=set();seen_theories=set()
    from core.json_io import read_json
    initial=read_json(store.parent/"renewal_initial_parents.json")
    seen_models.update(initial["evidenceDigests"])
    for n in range(201,208):
        plan=read_envelope(store/str(n)/"plan.json.gz")
        seen_models.update(plan["tasks"])
        seen_theories.update(t["id"] for task in plan["tasks"].values() for t in task["theories"])
    layout=generate(208,seen_models=seen_models,seen_theories=seen_theories,**args)
    assert layout["theoryCount"]==108
    assert len({t["id"] for m in layout["models"] for t in m["theories"]})==108
    for m in layout["models"]:
        assert len(m["theories"])==12
        assert [t["policy"] for t in m["theories"][:8]]==args["updated"]
        assert all(t["id"] not in seen_theories for t in m["theories"][9:])
    print("PASS real R208 input replay, 108 theories, all eight shared rules updateable")
base={"winWeight":.5,"winCap":None,"triCap":None}
assert len({mutate_rule(base,random.Random(i),attempt=1)["winWeight"] for i in range(96)})>10
