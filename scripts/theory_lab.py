"""Deterministic evolutionary theory grammar; no generated executable code."""
import math, random, hashlib, json
from itertools import permutations
import numpy as np
import settlement_rules as settlement

VERSION="theory-grammar-v1"
FAMILIES=("index","components","market","ensemble")
GENES={"winPower":(.2,1.8),"placePower":(0.,1.4),"edgePower":(-.2,1.5),
       "directPower":(0.,1.1),"minWinRatio":(.35,.95),"jointPower":(0.,1.4),
       "marketPower":(0.,1.0),"second":(-.25,.8),"other":(-.25,.8)}
def identifier(s):
    return hashlib.sha256(json.dumps(s,sort_keys=True,separators=(",",":")).encode()).hexdigest()[:16]

def effective_identifier(s):
    """Conservative equivalence: omit only genes provably unused by choose."""
    if s.get("grammar")!=VERSION:return identifier(s)
    effective=dict(s)
    if effective.get("pairMode")=="independent" and effective.get("structure")!="portfolio":
        for key in ("jointPower","marketPower"):effective.pop(key,None)
    if effective.get("edgePower")==0:effective.pop("context",None)
    if effective.get("structure")!="portfolio":effective.pop("portfolioMix",None)
    return identifier(effective)

def genome(s):
    if s.get("grammar")==VERSION:return dict(s)
    m=s.get("main","balanced")
    return {"grammar":VERSION,"family":s.get("family","index"),"main":"formula",
            "winPower":1. if m in ("prob","policy") else .45,
            "placePower":.25,"edgePower":1. if m in ("edge","balanced") else .1,
            "directPower":.8 if m=="direct" else 0.,"minWinRatio":.6,
            "jointPower":.7,"marketPower":.35,"second":s.get("second",0.),
            "other":s.get("other",0.),"delta":s.get("delta",0),
            "danger":bool(s.get("danger",False)),"context":"none","pairMode":"joint"}

def changes_from(parent,child):
    """Record parameter differences; metadata never enters the theory ID."""
    return {k:{"before":parent.get(k),"after":child.get(k)}
            for k in sorted(set(parent)|set(child)) if parent.get(k)!=child.get(k)}

def evolve(epoch,round_no,parents,count=12,*,lineage=None):
    # Only development-ranked parents, never check-year metrics.
    rng=random.Random(20261209+epoch*1009+round_no*313)
    originals=parents[:8] or [{"family":f,"main":"balanced"} for f in FAMILIES]
    seeds=[(s,genome(s)) for s in originals]
    result={}
    for i in range(count*4):
        original_a,a=rng.choice(seeds);original_b,b=rng.choice(seeds)
        c={k:rng.choice((a[k],b[k])) for k in a}
        c["family"]=rng.choice(FAMILIES) if i%4==0 else c["family"]
        c["pairMode"]=rng.choice(("joint","independent","joint"))
        c["context"]=rng.choice(("none","distance","surface","field"))
        c["danger"]=rng.choice((False,False,True))
        c["delta"]=rng.choice((-1,0,0,1))
        for k,(lo,hi) in GENES.items():
            if rng.random()<.55:c[k]=round(min(hi,max(lo,c[k]+rng.uniform(-.25,.25))),2)
        key=identifier(c)
        result[key]=c
        if lineage is not None:
            lineage[key]={"parentIds":[identifier(original_a),identifier(original_b)] if parents else [],
                          "seedFamilies":[a["family"],b["family"]],
                          "generationSeed":20261209+epoch*1009+round_no*313,
                          "generationIndex":i,
                          "changesFromFirstSeed":changes_from(a,c)}
        if len(result)>=count:break
    return list(result.values())

def blend(scores):
    groups=[scores[k] for k in ("index","components","market")]
    by=[{int(r["horse_number"]):r for r in g} for g in groups]
    out=[]
    for r in groups[0]:
        n=int(r["horse_number"]);q=dict(r)
        for key in ("d3_win_prob","d3_top3_prob","direct_ev"):
            q[key]=sum(w*max(float(g[n][key]),1e-9) for w,g in zip((.45,.4,.15),by))
        edge=q["d3_win_prob"]/max(q["d3_market_prob"],1e-8)
        ev=q["d3_win_prob"]*q["d3_expected_payout_multiple"]
        q.update(d3_edge=edge,d3_payout_ev=ev,d3_ev=max(.8*edge,1e-9)**.7*max(ev,1e-9)**.3)
        out.append(q)
    return out

def joint_matrix(rows,main):
    """Approximate unordered top-three probability by six PL permutations.
    Ability and market use the same structural model; not actual trio odds."""
    p=np.array([max(1e-7,float(r["d3_win_prob"])*.55+float(r["d3_top3_prob"])*.45) for r in rows])
    m=np.array([max(1e-7,float(r["d3_market_prob"])) for r in rows])
    def calc(w):
        w=w/w.sum();n=len(w)
        a=np.full((n,n),main);b,c=np.indices((n,n));idx=[a,b,c];v=np.zeros((n,n))
        for i,j,k in permutations((0,1,2)):
            x,y,z=w[idx[i]],w[idx[j]],w[idx[k]]
            v+=x*y*z/np.maximum(1-x,1e-8)/np.maximum(1-x-y,1e-8)
        v[a==b]=0;v[a==c]=0;v[b==c]=0
        return v
    return calc(p),calc(m)

def portfolio_pair(rows,allowed,n,eligible,merits,*,joint_power,market_power,mix,joint_cache=None):
    """Compare estimated joint ticket coverage and single-win merit; no actual odds."""
    shortlist=sorted(eligible,key=lambda k:(-merits[k],int(rows[k]["horse_number"])))[:3]
    candidates=[]
    for main in shortlist:
        if joint_cache is None:joint,market=joint_matrix(rows,main)
        else:
            if main not in joint_cache:joint_cache[main]=joint_matrix(rows,main)
            joint,market=joint_cache[main]
        matrix=np.maximum(joint,1e-12)**max(.05,joint_power)/np.maximum(market,1e-8)**market_power
        others=[k for k in allowed if k!=main]
        best=None
        for b in others:
            opp=sorted((k for k in others if k!=b),key=lambda k:(-matrix[b,k],int(rows[k]["horse_number"])))[:n-2]
            value=float(sum(matrix[b,k] for k in opp))/max(1,len(opp))
            item=(value,-int(rows[b]["horse_number"]),b,opp)
            if best is None or item[:2]>best[:2]:best=item
        candidates.append((main,best))
    win_max=max(merits[k] for k,_ in candidates);tri_max=max(x[0] for _,x in candidates)
    def objective(item):
        k,pair=item
        return ((1-mix)*merits[k]/max(win_max,1e-12)+mix*pair[0]/max(tri_max,1e-12),-int(rows[k]["horse_number"]))
    main,(_,_,b,opp)=max(candidates,key=objective)
    return main,b,opp


def choose(scored,danger,n,s,*,joint_cache=None):
    assert s["grammar"]==VERSION
    # Do not renormalize over excluded horses: they still run in the race.
    allowed=[i for i,r in enumerate(scored) if not s["danger"] or int(r["horse_number"]) not in danger]
    n=min(len(allowed),max(3,n+s["delta"]))
    if n<3:raise ValueError("Too few candidates")
    best=max(scored[i]["d3_win_prob"] for i in allowed)
    ctx=scored[0]
    context=s.get("context","none")
    mod=(.85 if ctx.get("distance_strength",.5)>.6 else 1.15) if context=="distance" else (.85 if ctx.get("surface_dirt",0) else 1.15) if context=="surface" else (.85 if len(scored)>=14 else 1.15) if context=="field" else 1.
    structure=s.get("structure")
    if structure=="race-switch":
        concentration=best/max(sum(scored[k]["d3_win_prob"] for k in allowed),1e-8)
        crowded=len(scored)>=14 or concentration<.22
        s={**s,"edgePower":s["edgePower"]*(1.35 if crowded else .65),"winPower":s["winPower"]*(.8 if crowded else 1.3),"marketPower":s["marketPower"]*(1.2 if crowded else .7)}
    keys=("d3_win_prob","d3_top3_prob","d3_ev","direct_ev")
    scales={key:max(1e-8,max(float(scored[k][key]) for k in allowed)) for key in keys} if structure=="additive" else {}
    def merit(r):
        if structure=="additive":
            weights=(s["winPower"],s["placePower"],s["edgePower"]*mod,s["directPower"])
            return sum(w*max(float(r[key]),1e-8)/scales[key] for key,w in zip(keys,weights))
        return (max(r["d3_win_prob"],1e-8)**s["winPower"]
                *max(r["d3_top3_prob"],1e-8)**s["placePower"]
                *max(r["d3_ev"],1e-8)**(s["edgePower"]*mod)
                *max(r["direct_ev"],1e-8)**s["directPower"])
    eligible=[i for i in allowed if scored[i]["d3_win_prob"]>=best*s["minWinRatio"]]
    main=max(eligible,key=lambda i:(merit(scored[i]),-int(scored[i]["horse_number"])))
    other=[i for i in allowed if i!=main]
    def rank(i,alpha):
        r=scored[i]
        return r["d3_top3_prob"]/max(.005,r["d3_market_prob"])**alpha
    if structure=="portfolio":
        main,b,opp=portfolio_pair(scored,allowed,n,eligible,{k:merit(scored[k]) for k in eligible},joint_power=s["jointPower"],market_power=s["marketPower"],mix=s.get("portfolioMix",.65),joint_cache=joint_cache)
    elif s["pairMode"]=="joint":
        # Cache is scoped to one race and one score family by the caller.
        if joint_cache is None:
            joint,market=joint_matrix(scored,main)
        else:
            if main not in joint_cache:joint_cache[main]=joint_matrix(scored,main)
            joint,market=joint_cache[main]
        matrix=np.maximum(joint,1e-12)**max(.05,s["jointPower"])/np.maximum(market,1e-8)**s["marketPower"]
        best_pair=None
        for b in other:
            opp=sorted((i for i in other if i!=b),key=lambda i:(-matrix[b,i]*rank(i,s["other"]),int(scored[i]["horse_number"])))[:n-2]
            value=sum(matrix[b,i]*rank(i,s["other"]) for i in opp)*rank(b,s["second"])
            pair=(value,-int(scored[b]["horse_number"]),b,opp)
            if best_pair is None or pair[:2]>best_pair[:2]:best_pair=pair
        _,_,b,opp=best_pair
    else:
        b=max(other,key=lambda i:(rank(i,s["second"]),-int(scored[i]["horse_number"])))
        opp=sorted((i for i in other if i!=b),key=lambda i:(-rank(i,s["other"]),int(scored[i]["horse_number"])))[:n-2]
    pred={"axes":[int(scored[main]["horse_number"]),int(scored[b]["horse_number"])],
          "opponents":[int(scored[i]["horse_number"]) for i in opp],
          "excluded":sorted(danger) if s["danger"] else []}
    settlement.main_horse(pred)
    return pred
