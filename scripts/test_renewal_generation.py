"""Isolated real-parent generation checks. Never writes a canonical plan."""
import copy
import json
from pathlib import Path
from core.renewal_generation import *
ROOT=Path(__file__).resolve().parents[1]
store=ROOT/"data/history_cache/continuous_lab"
parents=json.loads((store/"renewal_initial_parents.json").read_text())["parents"]
original=copy.deepcopy(parents)
assert len({model_id(e) for rows in parents.values() for e in rows})==9
assert all(model_id(e)==e["modelId"] for rows in parents.values() for e in rows)
# Use a fictional later cycle for isolated fixtures, not the R201 plan.
for n in (204,205,206,207,208,209):
    layout=generate(n,parents)
    assert layout==generate(n,parents)
    assert len(layout["models"])==9 and layout["theoryCount"]==108
    assert layout["categoryCounts"]=={"maintain":36,"improve":36,"explore":36}
    assert len({t["id"] for m in layout["models"] for t in m["theories"]})==108
    for m in layout["models"]:
        p=parents[m["role"]][(n-201)%3]
        if m["group"]=="maintain":
            assert structure(m["model"])==structure(p)
            assert m["theories"][8]["policy"]==initial_rule(p)
        elif m["group"]=="improve":
            assert 1<=len(changed_paths(structure(p),structure(m["model"])))<=3
        else:assert m["parentId"] is None
    blocked={m["modelIdentity"] for m in layout["models"] if m["group"]!="maintain"}
    alternate=generate(n,parents,seen_models=blocked)
    assert not (blocked & {m["modelIdentity"] for m in alternate["models"] if m["group"]!="maintain"})
assert parents==original
model={"structure":{"family":"index","blend":{"family":"components","weight":.2}}}
a={"horse_number":1,"d3_win_prob":.5,"d3_top3_prob":.7,"direct_ev":1.,"d3_market_prob":.3,"d3_expected_payout_multiple":3}
b={**a,"d3_win_prob":.25,"d3_top3_prob":.5}
assert abs(selection_scores(model,{"index":[a],"components":[b]})[0]["d3_win_prob"]-.45)<1e-12
assert score_families(model)==("components","index")
print("PASS real-parent isolated generation, 108 unique theories, 1-3 changes, repeat avoidance")

from select_renewal_parents import structural
assert structural({"family":"index"},{"family":"index","blend":{"family":"components","weight":.2}})[0]>0
assert structural({"family":"index","blend":{"family":"components","weight":.2}},{"family":"index","blend":{"family":"components","weight":.5}})[0]>0
