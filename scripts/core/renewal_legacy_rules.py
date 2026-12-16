"""Versioned compatibility adapter for previously researched selection/index rules.

Native inputs and dispatch remain identical to v1. Cross-family use is new:
expanded models expose probability-derived EV (not a learned direct-return
estimate), and selection models expose their existing probability vectors.
No result data, final odds or target labels are used by the adapter.
"""
from copy import deepcopy
import math

KIND="shared-legacy-v2"
NATIVE=("selection","index-policy")

def wrap(rule):
    if rule.get("kind")==KIND:
        rule=rule["legacy"]
    if rule.get("kind") not in NATIVE:
        raise ValueError("legacy rule kind required")
    field="spec" if rule["kind"]=="selection" else "policy"
    if set(rule)!={"kind",field} or not isinstance(rule[field],dict):
        raise ValueError("invalid legacy rule")
    return {"kind":KIND,"legacy":deepcopy(rule)}

def effective(rule):
    return {"kind":KIND,"legacy":effective_native(wrap(rule)["legacy"])}

def effective_native(rule):
    # Pure identity normalization for the standard-library public build.
    if rule.get("kind")=="selection":
        spec=deepcopy(rule["spec"])
        spec.pop("family",None)
        if spec.get("pairMode")=="independent" and spec.get("structure")!="portfolio":
            for k in ("jointPower","marketPower"):spec.pop(k,None)
        if spec.get("edgePower")==0:spec.pop("context",None)
        if spec.get("structure")!="portfolio":spec.pop("portfolioMix",None)
        return {"kind":"selection","spec":spec}
    return rule

def parts(rule):
    """Four structural classes; compare active genes, not stored dead genes."""
    r=effective(rule)["legacy"]
    s=r.get("spec",r.get("policy"))
    if r["kind"]=="selection":
        coefficient_keys=("winPower","placePower","edgePower","directPower","minWinRatio","jointPower","marketPower","second","other","portfolioMix")
        return (
            {k:s[k] for k in coefficient_keys if k in s},
            ("selection",s.get("grammar"),s.get("main"),s.get("structure"),s.get("context")),
            (s.get("danger",False),s.get("delta",0)),
            (s.get("pairMode","independent"),s.get("structure")=="portfolio"),
        )
    return (
        {k:s[k] for k in ("edge","place","minWinRatio","portfolioMix") if k in s},
        ("index-policy",s.get("structure")),
        (s.get("delta",0),),
        (s.get("structure")=="portfolio",),
    )

def coefficient_difference(a,b):
    from theory_lab import GENES
    bounds={**GENES,"edge":(0.,1.),"place":(0.,1.),"portfolioMix":(0.,1.)}
    keys=set(a)|set(b)
    return math.fsum(1. if k not in a or k not in b else min(1.,abs(float(a[k])-float(b[k]))/(bounds[k][1]-bounds[k][0])) for k in keys)/len(keys) if keys else 0.

def structural_difference(a,b):
    x,y=parts(a),parts(b)
    return (coefficient_difference(x[0],y[0])+sum(u!=v for u,v in zip(x[1:],y[1:])))/4

def mutate(rule,rng,group,expanded=False):
    from theory_lab import GENES
    r=wrap(rule)["legacy"]
    s=r.get("spec",r.get("policy"))
    if r["kind"]=="selection":
        bounds={**GENES,"portfolioMix":(0.,1.)}
        if group=="deepen":
            if s.get("grammar"):
                categories=[
                    ("formula",{"structure":["multiplicative","additive","race-switch","portfolio"],"context":["none","distance","surface","field"]}),
                    ("selection",{"danger":[False,True],"delta":[-1,0,1]}),
                    ("combination",{"pairMode":["independent","joint"]}),
                ]
            else:
                categories=[("formula",{"main":["prob","edge","direct","balanced","policy"]}),("selection",{"danger":[False,True],"delta":[-1,0,1]})]
            for _, choices in rng.sample(categories,rng.randint(1,min(2,len(categories)))):
                k=rng.choice(list(choices))
                s[k]=rng.choice([v for v in choices[k] if v!=s.get(k)])
        # Do not manufacture missing legacy genes in a simple coefficient mutation.
        active=effective(wrap(r))["legacy"]["spec"]
        keys=[k for k in bounds if k in s and k in active]
    else:
        bounds={"edge":(0.,1.),"place":(0.,1.),"minWinRatio":(.2,.95),"portfolioMix":(0.,1.)}
        if group=="deepen":
            choices=["multiplicative","additive","race-switch","portfolio"]
            if rng.random()<.5:
                s["structure"]=rng.choice([x for x in choices if x!=s.get("structure")])
            else:
                s["delta"]=rng.choice([x for x in (-1,0,1) if x!=s.get("delta",0)])
        keys=[k for k in bounds if k in s]
    for k in rng.sample(keys,rng.randint(1,min(3,len(keys)))) if keys else []:
        lo,hi=bounds[k];old=float(s[k])
        step=(hi-lo)*rng.uniform(.15,.65) if expanded else (hi-lo)*rng.uniform(.02,.15)
        options=[round(max(lo,old-step),4),round(min(hi,old+step),4)]
        s[k]=rng.choice([x for x in options if x!=old])
    return wrap(r)

def proxy_selection_rows(day,race,names,w,p,m):
    """Explicit expanded-to-selection projection from pre-race information."""
    import continuous_lab as lab
    features={int(r["horse_number"]):r for r in lab.features(day,race)}
    if set(features)!=set(map(int,names)):
        raise ValueError("cross-family feature coverage mismatch")
    rows=[]
    for no,win,place,market in zip(names,w,p,m,strict=True):
        no=int(no);win=float(win);place=float(place);market=float(market)
        edge=win/max(market,1e-8);multiple=1/max(market,1e-8);ev=win*multiple
        merit=max(.8*edge,1e-9)**.7*max(ev,1e-9)**.3
        rows.append({**features[no],"horse_number":no,"d3_win_prob":win,
                     "d3_top3_prob":place,"d3_market_prob":market,
                     "d3_edge":edge,"d3_expected_payout_multiple":multiple,
                     "d3_payout_ev":ev,"d3_ev":merit,"direct_ev":merit})
    return rows

def predict(rule,*,expanded,entry,day,race,hs,scored,names,w,p,m,original,danger,n,joint_cache=None):
    import continuous_lab as lab
    import raw_racing_research as raw
    r=wrap(rule)["legacy"]
    if r["kind"]=="selection":
        rows=proxy_selection_rows(day,race,names,w,p,m) if expanded and scored is None else scored
        return lab.choose(rows,danger,n,r["spec"],joint_cache=joint_cache)
    # Match the historical expanded cold-start contract exactly.
    if expanded and entry["probabilities"] is None:
        return deepcopy(original)
    horses=hs if expanded else [{"no":int(x)} for x in names]
    import numpy as np
    return raw.select(horses,np.asarray(w),np.asarray(p),np.asarray(m),original,r["policy"])
