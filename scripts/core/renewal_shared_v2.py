"""Common inference over both model families' existing probability vectors.
Legacy portable rules take the exact previous inference path by default.
No results or settled payouts enter these functions.
"""
from itertools import permutations
import numpy as np
from .renewal_rules import evaluate_portable, _normalized, _ordered_probability
from .renewal_rule_policy import canonical_rule, DEFAULT

def evaluate_shared(horses,win,top3,market,opponent_count,rules):
    n=len(horses)
    if n<3 or len(set(horses))!=n or type(opponent_count) is not int or not 1<=opponent_count<=n-2:
        raise ValueError("invalid runners or ticket count")
    rules=[canonical_rule(r) for r in rules]
    portable=[(i,r) for i,r in enumerate(rules) if all(r[k]==DEFAULT[k] for k in ("jointBlend","formula","selection","combination"))]
    result=[None]*len(rules)
    if portable:
        picks=evaluate_portable(horses,win,top3,market,opponent_count,[{k:r[k] for k in ("winWeight","winCap","triCap")} for _,r in portable])
        for (i,_),pick in zip(portable,picks,strict=True):
            result[i]=pick
    if len(portable)==len(rules):
        return result
    order=np.argsort(horses,kind="stable")
    names=np.asarray(horses)[order]
    w,p,m=(_normalized(np.asarray(v,dtype=float)[order],n) for v in (win,top3,market))
    idx=np.arange(n)
    valid=~np.eye(n,dtype=bool)
    distinct=(idx[:,None,None]!=idx[None,:,None]) & (idx[:,None,None]!=idx[None,None,:]) & (idx[None,:,None]!=idx[None,None,:])
    market_joint=_ordered_probability(m)
    variants={}
    for i,r in enumerate(rules):
        if result[i] is not None:
            continue
        key=tuple(r[k] for k in ("jointBlend","formula","winCap","triCap","combination"))
        if key not in variants:
            blend=r["jointBlend"]
            joint=_ordered_probability(blend*w+(1-blend)*p)
            if r["formula"]=="probability":
                win_score=w
                ordered=joint
            else:
                wp=1/np.maximum(m,1e-8)
                tp=1/np.maximum(market_joint,1e-8)
                if r["winCap"] is not None:wp=np.minimum(wp,r["winCap"])
                if r["triCap"] is not None:tp=np.minimum(tp,r["triCap"])
                win_score=w*wp
                ordered=joint*tp
                if r["formula"]=="edge":
                    win_score=np.log1p(win_score)
                    ordered=np.log1p(ordered)
            perms=np.stack([ordered.transpose(a) for a in permutations((0,1,2))])
            tri={"mean":np.mean,"minimum":np.min,"maximum":np.max}[r["combination"]](perms,axis=0)
            tri=np.where(distinct,tri,-np.inf)
            opp=np.argsort(-tri,axis=2,kind="stable")[:,:,:opponent_count]
            tri_score=np.take_along_axis(tri,opp,axis=2).mean(axis=2)
            variants[key]=(win_score,tri_score,opp)
        win_score,tri_score,opp=variants[key]
        weight=r["winWeight"]
        objective=weight*win_score[:,None]+(1-weight)*np.where(valid,tri_score,0.)
        objective=np.where(valid,objective,-np.inf)
        if r["selection"]!="joint":
            primary=win_score if r["selection"]=="win-first" else p
            main=int(np.argmax(primary))
            objective[np.arange(n)!=main,:]=-np.inf
        candidates=np.argwhere(objective==np.max(objective))
        a,b=max((tuple(x) for x in candidates),key=lambda x:(float(tri_score[x]),float(win_score[x[0]]),-int(names[x[0]]),-int(names[x[1]])))
        result[i]={"axes":[int(names[a]),int(names[b])],"opponents":[int(names[c]) for c in opp[a,b]],"excluded":[]}
    return result
