"""Run the shared rule contract without creating a canonical round."""
import numpy as np
from core.renewal_rules import *
from core.renewal_rules import _ordered_probability
from core.renewal_layout import full_common_prediction_difference

assert len(common_rules())==8 and common_rules()[:4]==list(FIXED_RULES)
for invalid in (INITIAL_UPDATED_RULES[:3],(FIXED_RULES[0],*INITIAL_UPDATED_RULES[:3])):
    try:common_rules(invalid)
    except ValueError:pass
    else:raise AssertionError("invalid common rule bank accepted")
assert common_rules(INITIAL_COMMON_RULES)==common_rules()
changed=list(INITIAL_COMMON_RULES);changed[0]={"winWeight":.99,"winCap":None,"triCap":None}
assert common_rules(changed)[0]==changed[0] and common_rules(changed)[1:]==list(INITIAL_COMMON_RULES[1:])
w=[.4,.3,.2,.08,.02]; p=[.8,.7,.6,.5,.4]; m=[.22,.25,.28,.15,.1]
names=[5,2,3,1,4]
pred=evaluate_common(names,w,p,m,2)
assert len(pred)==8 and pred==evaluate_common(names,w,p,m,2)
assert pred[0]["axes"][0]==5
for pick in pred:
    assert len(pick["axes"])==2 and len(pick["opponents"])==2
    assert len(set(pick["axes"]+pick["opponents"]))==4
    assert set(pick["axes"]+pick["opponents"])<=set(names)
assert abs(_ordered_probability(np.array(w)).sum()-1)<1e-10
assert pred==evaluate_common(names[::-1],w[::-1],p[::-1],m[::-1],2)
# Check every ordering, not just reversal; include exact ties.
from itertools import permutations
for vectors in ((w,p,m),([.2]*5,[.6]*5,[.2]*5)):
    expected=evaluate_common(names,*vectors,2)
    for order in permutations(range(5)):
        def reorder(v):return [v[i] for i in order]
        assert evaluate_common(reorder(names),*(reorder(v) for v in vectors),2)==expected
rows=[{"horse_number":h,"d3_win_prob":a,"d3_top3_prob":b,"d3_market_prob":c,
       "win_payout":999999,"is_winner":True} for h,a,b,c in zip(names,w,p,m)]
assert evaluate_common(*selection_inputs(rows),2)==pred
assert evaluate_common(*index_inputs([{"no":h} for h in names],{"probabilities":[w,p,m]}),2)==pred
try:index_inputs([],{"probabilities":None})
except ValueError:pass
else:raise AssertionError("missing scores accepted")
try:evaluate_common(names,w,p,[0]*5,2)
except ValueError:pass
else:raise AssertionError("invalid market accepted")
print("PASS shared outcome-blind eight-rule evaluator and adapters")
