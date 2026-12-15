"""Shared, outcome-blind rule evaluator for the renewal (isolated adapter).

All eight rules see the same model scores and market probability proxy.
Estimated payouts are inverse pre-race market probabilities, not settled
payouts or observed final odds. PL is an initial approximation, not a fitted
trifecta market. No canonical research state is read or written here.
"""
from itertools import permutations
import numpy as np
from .renewal_layout import fingerprint

VERSION="renewal-common-v1"
# Legacy R201–207 seed bank; R208 onward all eight slots are replaceable.
# The cap values and weight choices are conservative initial implementation
# parameters, not empirical performance claims.
FIXED_RULES=(
    {"winWeight":1., "winCap":None,"triCap":None},
    {"winWeight":0., "winCap":None,"triCap":None},
    {"winWeight":.5,"winCap":None,"triCap":None},
    {"winWeight":.5,"winCap":30.,"triCap":3000.},
)
INITIAL_UPDATED_RULES=(
    {"winWeight":.75,"winCap":None,"triCap":None},
    {"winWeight":.25,"winCap":None,"triCap":None},
    {"winWeight":.75,"winCap":30.,"triCap":3000.},
    {"winWeight":.25,"winCap":30.,"triCap":3000.},
)

ALL_COMMON_START_ROUND=208
INITIAL_COMMON_RULES=(*FIXED_RULES,*INITIAL_UPDATED_RULES)

def common_rules(updated=INITIAL_UPDATED_RULES):
    # Four-slot boundaries are immutable historical evidence. Eight-slot
    # banks are the current contract; keep ordering and identity on migration.
    if len(updated)==4:rules=[dict(r) for r in (*FIXED_RULES,*updated)]
    elif len(updated)==8:rules=[dict(r) for r in updated]
    else:raise ValueError("four legacy or eight current common rules required")
    if len({fingerprint(r) for r in rules})!=8:
        raise ValueError("eight distinct common rules required")
    for r in rules:
        if set(r)!={"winWeight","winCap","triCap"} or not 0<=r["winWeight"]<=1:
            raise ValueError("invalid rule")
        if any(v is not None and (not np.isfinite(v) or v<1) for v in (r["winCap"],r["triCap"])):
            raise ValueError("invalid cap")
    return rules

def _normalized(values,n):
    v=np.asarray(values,dtype=float)
    if v.shape!=(n,) or not np.isfinite(v).all() or (v<0).any() or v.sum()<=0:
        raise ValueError("invalid pre-race probability vector")
    v=np.maximum(v,1e-8)
    return v/v.sum()

def _ordered_probability(weights):
    """PL probability for every ordered triple of distinct runners."""
    x=weights[:,None,None]; y=weights[None,:,None]; z=weights[None,None,:]
    idx=np.arange(len(weights))
    distinct=(idx[:,None,None]!=idx[None,:,None]) & (idx[:,None,None]!=idx[None,None,:]) & (idx[None,:,None]!=idx[None,None,:])
    return np.where(distinct,x*y*z/np.maximum(1-x,1e-8)/np.maximum(1-x-y,1e-8),0.)

def selection_inputs(scored):
    """Existing selection family adapter: consume only model output fields."""
    return ([int(h["horse_number"]) for h in scored],
            [h["d3_win_prob"] for h in scored],
            [h["d3_top3_prob"] for h in scored],
            [h["d3_market_prob"] for h in scored])

def index_inputs(horses,entry):
    """Expanded index adapter. Missing scores require explicit warm-up policy."""
    if entry["probabilities"] is None:
        raise ValueError("cold-start score missing; no unverified prediction substitution")
    return ([int(h["no"]) for h in horses],*entry["probabilities"])

def evaluate_common(horses,win,top3,market,opponent_count,updated=INITIAL_UPDATED_RULES):
    return evaluate_portable(horses,win,top3,market,opponent_count,common_rules(updated))

def evaluate_portable(horses,win,top3,market,opponent_count,rules):
    """Return eight predictions using one per-race probability calculation.
    The trifecta contract covers all six orders for each two-axis/opponent
    combination. The mean estimated per-ticket ROI is compared to win ROI.
    """
    n=len(horses)
    if n<3 or len(set(horses))!=n or type(opponent_count) is not int or not 1<=opponent_count<=n-2:
        raise ValueError("invalid runners or ticket count")
    order=np.argsort(horses,kind="stable")
    names=np.asarray(horses)[order]
    # Sort before normalization so floating-point reductions have a fixed order.
    def canonical(values):
        v=np.asarray(values,dtype=float)
        if v.shape!=(n,):raise ValueError("invalid pre-race probability vector")
        return _normalized(v[order],n)
    w,p,m=(canonical(v) for v in (win,top3,market))
    # The blend matches the existing joint-probability approximation.
    joint=_ordered_probability(.55*w+.45*p)
    market_joint=_ordered_probability(m)
    win_proxy=1/np.maximum(m,1e-8)
    tri_proxy=1/np.maximum(market_joint,1e-8)
    idx=np.arange(n); distinct=(idx[:,None,None]!=idx[None,:,None]) & (idx[:,None,None]!=idx[None,None,:]) & (idx[None,:,None]!=idx[None,None,:])
    variants={}
    result=[]
    for rule in rules:
        if set(rule)!={"winWeight","winCap","triCap"} or not 0<=rule["winWeight"]<=1 or any(v is not None and (not np.isfinite(v) or v<1) for v in (rule["winCap"],rule["triCap"])):
            raise ValueError("invalid portable rule")
        caps=(rule["winCap"],rule["triCap"])
        if caps not in variants:
            wp=win_proxy if caps[0] is None else np.minimum(win_proxy,caps[0])
            tp=tri_proxy if caps[1] is None else np.minimum(tri_proxy,caps[1])
            # Average EV of the six ordered tickets, all paid at estimated
            # multipliers derived from pre-race information only.
            ordered=joint*tp
            tri=sum(ordered.transpose(axes) for axes in permutations((0,1,2)))/6
            tri=np.where(distinct,tri,-np.inf)
            opp=np.argsort(-tri,axis=2,kind="stable")[:,:,:opponent_count]
            tri_mean=np.take_along_axis(tri,opp,axis=2).mean(axis=2)
            variants[caps]=(w*wp,tri_mean,opp)
        win_ev,tri_ev,opp=variants[caps]
        weight=rule["winWeight"]
        # Mask diagonal after arithmetic to avoid 0 * -inf.
        valid=~np.eye(n,dtype=bool)
        objective=weight*win_ev[:,None]+(1-weight)*np.where(valid,tri_ev,0.)
        objective=np.where(valid,objective,-np.inf)
        # Deterministic secondary criterion for ties, including the win-only
        # rule; horse order is the final tie-break.
        best=np.max(objective)
        candidates=np.argwhere(objective==best)
        a,b=max((tuple(x) for x in candidates),
                key=lambda x:(float(tri_ev[x]),float(win_ev[x[0]]),-int(names[x[0]]),-int(names[x[1]])))
        result.append({"axes":[int(names[a]),int(names[b])],
                       "opponents":[int(names[c]) for c in opp[a,b]],"excluded":[]})
    return result
