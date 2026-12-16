"""UI data contract with real isolated completed-boundary artifacts."""
import argparse
from pathlib import Path
from core.renewal_envelope import read_envelope
from core.renewal_rule_state_v2 import initialize,rule_snapshot,advance
from core.renewal_rule_public_v2 import public_parent_rules,candidate_slots
from core.renewal_layout import ROLES
from renewal_v2_trial import fixture,ROOT

def run(root):
    plans={h:read_envelope(root/(h+"-full-plan.json.gz")) for h in "ABC"}
    results={h:read_envelope(root/(h+"-full-summary.json.gz")) for h in "ABC"}
    state=initialize(plans["A"]["layout"]["round"],{
        h:rule_snapshot(plans[h]["layout"]["round"]-3,plans[h]["seedParents"],fixture(h)["bank"]) for h in "ABC"})
    seed=public_parent_rules(state)
    assert all(seed[h][r]["metric"] is None for h in "ABC" for r in ROLES)
    metrics={}
    for h in "ABC":
        before=public_parent_rules(state,metrics)
        p,b=plans[h],results[h]
        state=advance(state,p,b);metrics[h]=b["parentRules"]
        after=public_parent_rules(state,metrics)
        assert all(after[k]==before[k] for k in "ABC" if k!=h)
        assert all(after[h][r]["metric"]==metrics[h]["metrics"][metrics[h]["parentIds"][r]]["selectedMetric"] for r in ROLES)
        assert all(after[h][r]["label"].startswith(f'R{b["round"]}-L') for r in ROLES)
        rows=sorted((t for m in p["layout"]["models"] for t in m["theories"]),key=lambda t:t["number"])
        slots=candidate_slots({"ruleMode":"shared-v2","ruleBank":p["layout"]["ruleBank"],"specs":{t["id"]:{} for t in rows}})
        assert len(slots)==108
        assert all(slots[t["id"]]["ruleGroup"]==t["ruleGroup"] for t in rows)
        assert all(slots[t["id"]]["modelRole"]==ROLES[(t["number"]-1)%3] for t in rows)
    assert candidate_slots({})=={}
    html=(ROOT/"logic-lab.html").read_text();js=(ROOT/"logic-lab.js").read_text()
    assert 'id="lab-parent-rule-section" hidden' in html
    assert 'id="lab-policy-history-v2" hidden' in html
    assert 'ruleModeFirstCompleted' in js and 'renderParentRules(d)' in js
    print("PASS v2 parent rules, actual selection metrics, numbering, legacy visibility")
if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--inputs",type=Path,default=Path("trial-input"));run(a.parse_args().inputs)
