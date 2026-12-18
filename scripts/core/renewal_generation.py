"""Deterministic, bounded generation for the three-heat renewal.

Pure in-memory generation; the canonical runner must enforce its own stop
and persistence gates. This module never reads or writes canonical plans.
Legacy score families can evolve by blending a bounded fraction of another
pre-race score family; expanded models mutate active learning parameters.
"""
from copy import deepcopy
import random
from .renewal_layout import build_layout,fingerprint,ROLES,heat_for_round,parent_slot_count,active_slot,CULTIVATION_START,CULTIVATION_ROLES,model_count
from .renewal_rules import common_rules,INITIAL_UPDATED_RULES
from .index_score_cache import effective_model_config

VERSION="renewal-generation-v1"
FAMILIES=("index","components","market","ensemble")
ATTEMPTS=96
CHOICES={"window":(12000,22000,30000,40000,60000,90000),
         "refit":(8,12,16),"leaves":(8,12,18,24),"iterations":(55,75,100),
         "regularization":(7,12,20),"featureMode":("all","form","speed")}
BLEND_WEIGHTS=(.1,.2,.35,.5)

def structure(model):
    s=deepcopy(model["structure"])
    if s["family"]=="expanded":s["config"]=effective_model_config(s["config"])
    return s

def model_id(model):
    return fingerprint(structure(model))

def theory_id(model,rule):
    return fingerprint({"model":model_id(model),"rule":effective_rule(rule)})

def effective_rule(rule):
    if rule.get("kind") in ("shared-v2","shared-legacy-v2"):
        from .renewal_rule_policy import canonical_rule
        from .renewal_legacy_rules import KIND,effective
        r=canonical_rule(rule)
        return effective(r) if r.get("kind")==KIND else r
    from .renewal_legacy_rules import effective_native
    return effective_native(rule)

def initial_rule(parent):
    if "bestRule" in parent:return deepcopy(parent["bestRule"])
    s=parent["spec"]
    if s["family"]=="expanded":return {"kind":"index-policy","policy":deepcopy(s["policy"])}
    return {"kind":"selection","spec":deepcopy(s)}

def changed_paths(a,b,prefix=""):
    if isinstance(a,dict) and isinstance(b,dict):
        result=[]
        for k in sorted(set(a)|set(b)):
            path=f"{prefix}.{k}" if prefix else k
            if k not in a or k not in b:result.append(path)
            else:result.extend(changed_paths(a[k],b[k],path))
        return result
    return [prefix] if a!=b else []

def mutate_model(parent,rng):
    item=deepcopy(parent)
    base=structure(parent)
    item["bestRule"]=initial_rule(parent)
    if base["family"]!="expanded":
        # A single composite blend setting; the original score family remains
        # the base. No use of target outcomes or other heat's parent models.
        alt=rng.choice([f for f in FAMILIES if f!=base["family"]])
        item["structure"]={**base,"blend":{"family":alt,"weight":rng.choice(BLEND_WEIGHTS)}}
    else:
        cfg=deepcopy(parent["spec"]["config"])
        active=effective_model_config(cfg)
        options=[k for k in CHOICES if k in active and any(v!=cfg[k] for v in CHOICES[k])]
        if cfg.get("algorithm")=="extra-trees":options=[k for k in options if k not in ("iterations","regularization")]
        if not options:raise ValueError("no active mutation parameters")
        for k in rng.sample(options,rng.randint(1,min(3,len(options)))):
            choices=list(CHOICES[k])
            if cfg.get("algorithm")=="extra-trees" and k=="window":choices=[v for v in choices if v<=22000]
            alternatives=[v for v in choices if v!=cfg[k]]
            if alternatives:cfg[k]=rng.choice(alternatives)
        item["spec"]={**item["spec"],"config":cfg}
        item["structure"]={"family":"expanded","config":effective_model_config(cfg)}
    changes=changed_paths(base,structure(item))
    # The blend is one model setting; its components are counted as leaves
    # if an already blended parent changes them.
    if not 1<=len(changes)<=3:return None
    item["modelChanges"]=changes
    item["modelId"]=model_id(item)
    return item

def explore_model(seed):
    import raw_racing_research as raw
    rng=random.Random(seed)
    cfg=raw.configuration(seed)
    alg=rng.choice(("histogram","logistic","extra-trees"))
    cfg["algorithm"]=alg
    if alg=="extra-trees":cfg.update(window=min(cfg["window"],22000),refit=16)
    if alg=="logistic":cfg.update(window=min(cfg["window"],40000),refit=max(cfg["refit"],12))
    if rng.random()<.5:cfg["raceClassMode"]=rng.choice(("current","transition"))
    policy={"edge":.2,"place":.35,"delta":0,"minWinRatio":.45}
    s={"family":"expanded","config":cfg,"policy":policy}
    item={"structure":{"family":"expanded","config":effective_model_config(cfg)},"spec":s,
          "bestRule":{"kind":"index-policy","policy":policy},"ruleOrigin":"initial-default"}
    item["modelId"]=model_id(item)
    return item

def mutate_rule(base,rng,large=False,attempt=0):
    result=deepcopy(base)
    kind=base.get("kind")
    if kind=="selection":
        from theory_lab import genome,GENES
        result["spec"]=genome(result["spec"])
        s=result["spec"]
        keys=list(GENES)
        for k in rng.sample(keys,3 if large else 1):
            lo,hi=GENES[k];scale=(.5 if large else .12) if not attempt else rng.uniform(.25,.6) if large else rng.uniform(.025,.15)
            value=round(max(lo,min(hi,s[k]+rng.choice((-1,1))*(hi-lo)*scale)),2)
            if value==s[k]:value=round(max(lo,min(hi,s[k]-rng.choice((-1,1))*(hi-lo)*scale)),2)
            s[k]=value
    elif kind=="index-policy":
        s=result["policy"]
        bounds={"edge":(0.,1.),"place":(0.,1.),"minWinRatio":(.2,.9)}
        for k in rng.sample(list(bounds),3 if large else 1):
            lo,hi=bounds[k];old=s.get(k,.45 if k=="minWinRatio" else 0.)
            step=(hi-lo)*((.45 if large else .1) if not attempt else rng.uniform(.25,.6) if large else rng.uniform(.025,.15))
            direction=(1 if old+step<=hi else -1) if not attempt else rng.choice((-1,1))
            s[k]=round(max(lo,min(hi,old+direction*step)),2)
    else:
        # Portable expected-return rule (eligible for later common-rule review).
        old=result["winWeight"]
        step=(.3 if large else .05) if not attempt else rng.uniform(.15,.55) if large else rng.uniform(.01,.12)
        direction=(1 if old+step<=1 else -1) if not attempt else rng.choice((-1,1))
        result["winWeight"]=round(max(0.,min(1.,old+direction*step)),2)
        if large:result["winCap"]=rng.choice((12.,20.,45.,None));result["triCap"]=rng.choice((1000.,2000.,5000.,None))
    return result

def new_rule(rng):
    return {"winWeight":rng.randint(1,99)/100,
            "winCap":rng.choice((None,12.,20.,40.,60.)),
            "triCap":rng.choice((None,1000.,2000.,4000.,6000.))}

def generate(round_no,parents,*,updated=INITIAL_UPDATED_RULES,seen_models=(),seen_theories=(),retired=None,models_only=False,cultivation=None):
    shared=common_rules(updated)
    shared_keys={fingerprint(effective_rule(r)) for r in shared}
    occupied={model_id(e) for rows in parents.values() for e in rows}
    past_models=set(seen_models);past_theories=set(seen_theories)
    used=set(occupied)
    def maintain(p):return deepcopy(p)
    def unique(candidate):
        if candidate is None:return None
        key=model_id(candidate)
        if key in used or key in past_models:return None
        if any(theory_id(candidate,r) in past_theories for r in shared):return None
        used.add(key)
        return candidate
    def improve(p,seed):
        rng=random.Random(seed)
        for _ in range(ATTEMPTS):
            x=unique(mutate_model(p,rng))
            if x is not None:return x
        # The coarse legacy blend grid has only twelve possibilities per
        # family. Exhaustion is expected as the historical exclusion set grows.
        # Extend the same parent-local setting, not the model family or quota.
        base=structure(p)
        if base["family"]!="expanded":
            for denominator in (100,1000,10000):
                candidates=[(f,i/denominator) for f in FAMILIES if f!=base["family"]
                            for i in range(1,denominator//2+1)]
                rng.shuffle(candidates)
                for family,weight in candidates:
                    item=deepcopy(p)
                    item["bestRule"]=initial_rule(p)
                    item["structure"]={**base,"blend":{"family":family,"weight":weight}}
                    item["modelChanges"]=changed_paths(base,structure(item))
                    item["modelId"]=model_id(item)
                    if not 1<=len(item["modelChanges"])<=3:continue
                    x=unique(item)
                    if x is not None:return x
        else:
            # Keep algorithm and all other settings unchanged; widen the
            # existing training-window grid within the original safe bounds.
            cfg=p["spec"]["config"]
            cap=22000 if cfg.get("algorithm")=="extra-trees" else 40000 if cfg.get("algorithm")=="logistic" else 90000
            windows=list(range(12000,cap+1,100))
            rng.shuffle(windows)
            for window in windows:
                item=deepcopy(p)
                item["bestRule"]=initial_rule(p)
                item["spec"]["config"]["window"]=window
                item["structure"]={"family":"expanded","config":effective_model_config(item["spec"]["config"])}
                item["modelChanges"]=changed_paths(base,structure(item))
                item["modelId"]=model_id(item)
                if not 1<=len(item["modelChanges"])<=3:continue
                x=unique(item)
                if x is not None:return x
        raise ValueError("bounded evolution exhausted; retain prior state")
    def explore(role,seed):
        archive=[e["parent"] for e in (retired or {}).get(heat_for_round(round_no,parent_slot_count(parents)==1),[]) if e.get("role")==role and e["parent"]["structure"]["family"]=="expanded"]
        for i in range(ATTEMPTS):
            candidate=explore_model(seed+i*7919)
            # Borrow only a single non-current historical setting from the
            # same heat; never restore the archived model or add a slot.
            if archive and i%2==0:
                old=archive[(seed+i)%len(archive)]["spec"]["config"]
                cfg=candidate["spec"]["config"]
                choices=[k for k in ("featureMode","raceClassMode") if k in old]
                if choices:
                    k=choices[(seed+i)%len(choices)];cfg[k]=old[k]
                    candidate["structure"]={"family":"expanded","config":effective_model_config(cfg)}
                    candidate["modelId"]=model_id(candidate)
            x=unique(candidate)
            if x is not None:return x
        raise ValueError("bounded exploration exhausted; retain prior state")
    if models_only:
        from .renewal_layout import GROUPS
        count=parent_slot_count(parents)
        if len(occupied)!=3*count:
            raise ValueError("distinct parent models required")
        slot=active_slot(round_no,parents)
        models=[]
        for group_index,group in enumerate(GROUPS if cultivation is None else GROUPS[:2]):
            for role_index,role in enumerate(ROLES):
                parent=parents[role][slot] if group!="explore" else None
                seed=round_no*100003+group_index*1009+role_index*31
                m=maintain(parent) if group=="maintain" else improve(parent,seed) if group=="improve" else explore(role,seed)
                models.append({"group":group,"role":role,"parentSlot":slot if parent is not None else None,
                    "parentId":parent["id"] if parent is not None else None,"model":m,"modelIdentity":model_id(m)})
        if round_no>=CULTIVATION_START:
            if count!=1 or not isinstance(cultivation,dict) or not set(cultivation)<=set(CULTIVATION_ROLES):
                raise ValueError("fixed cultivation allocation required")
            sources=[p for p in cultivation.values() if p is not None]
            if (len({model_id(p) for p in sources})!=len(sources) or any(model_id(p) in occupied for p in sources)
                or (round_no!=CULTIVATION_START and len(sources)!=len(cultivation))
                or (round_no==CULTIVATION_START and set(cultivation)!=set(CULTIVATION_ROLES))):
                raise ValueError("invalid cultivation sources")
            extra=2
            for i,role in enumerate(CULTIVATION_ROLES):
                parent=cultivation.get(role)
                group="cultivate" if role in cultivation else "explore"
                if group=="explore":
                    role=str(extra);extra+=1
                seed=round_no*100003+3027+i*31
                model=improve(parent,seed) if parent is not None else explore(None,seed)
                models.append({"group":group,"role":role,"parentSlot":None,
                    "parentId":parent["id"] if parent is not None else None,"model":model,"modelIdentity":model_id(model)})
            model=explore(None,round_no*100003+3027+5*31)
            models.append({"group":"explore","role":"1","parentSlot":None,"parentId":None,"model":model,"modelIdentity":model_id(model)})
        elif cultivation is not None:
            if len(cultivation)>2 or len({model_id(p) for p in cultivation})!=len(cultivation) or any(model_id(p) in occupied for p in cultivation):
                raise ValueError("invalid cultivation sources")
            for i in range(3):
                parent=cultivation[i] if i<len(cultivation) else None
                group="cultivate" if parent is not None else "explore"
                role=str(i+1) if parent is not None else str(i-len(cultivation)+1)
                seed=round_no*100003+3027+i*31
                model=improve(parent,seed) if parent is not None else explore(None,seed)
                models.append({"group":group,"role":role,"parentSlot":None,
                    "parentId":parent["id"] if parent is not None else None,"model":model,"modelIdentity":model_id(model)})
        if len(models)!=model_count(round_no) or len({m["modelIdentity"] for m in models})!=model_count(round_no):
            raise ValueError("duplicate model")
        return models
    def specific(m,role,group,seed):
        rng=random.Random(seed+391)
        base=initial_rule(m)
        used_rules=set(shared_keys)
        rules=[]
        # A parent's best rule may equal a common rule; keep it in the
        # common slot and select an additional distinct local seed instead.
        # New models have no proven best rule yet; their deterministic seed
        # is not represented as a researched winner.
        for i in range(4):
            for attempt in range(ATTEMPTS):
                if i==0 and attempt==0:r=deepcopy(base)
                elif i==1:r=mutate_rule(base,rng,attempt=attempt)
                elif i==2:r=mutate_rule(base,rng,True,attempt=attempt)
                else:
                    r=new_rule(rng)
                    if attempt>=32:
                        # Extend the portable search space rather than repeat
                        # a finite set of previously researched local rules.
                        r["winWeight"]=rng.randint(1,999)/1000
                        r["winCap"]=rng.choice((None,float(rng.randint(8,100))))
                        r["triCap"]=rng.choice((None,float(rng.randint(500,10000))))
                key=fingerprint(effective_rule(r))
                reusable=i==0 and attempt==0 and group=="maintain"
                if key in used_rules or (not reusable and theory_id(m,r) in past_theories):continue
                used_rules.add(key);rules.append(r);break
            else:raise ValueError("bounded local rule generation exhausted")
        return rules
    layout=build_layout(round_no,parents,maintain=maintain,improve=improve,explore=explore,
                        identity=model_id,common=lambda m:shared,specific=specific,policy_identity=theory_id)
    return {**layout,"generationVersion":VERSION}

def score_families(model):
    s=structure(model)
    if s["family"]=="expanded":raise ValueError("expanded model needs chronological index scorer")
    return tuple(sorted({s["family"],s.get("blend",{}).get("family",s["family"])}))

def selection_scores(model,scores):
    """Apply optional legacy-model blend to pre-race score rows only."""
    s=structure(model);base=scores[s["family"]]
    if "blend" not in s:return base
    blend=s["blend"];w=blend["weight"]
    if blend["family"]==s["family"] or not 0<w<1:raise ValueError("invalid model blend")
    other={int(r["horse_number"]):r for r in scores[blend["family"]]}
    if set(other)!={int(r["horse_number"]) for r in base}:raise ValueError("score coverage mismatch")
    output=[]
    for r in base:
        q=dict(r);o=other[int(r["horse_number"])]
        for k in ("d3_win_prob","d3_top3_prob","direct_ev"):
            q[k]=(1-w)*r[k]+w*o[k]
        edge=q["d3_win_prob"]/max(q["d3_market_prob"],1e-8)
        ev=q["d3_win_prob"]*q["d3_expected_payout_multiple"]
        q.update(d3_edge=edge,d3_payout_ev=ev,d3_ev=max(.8*edge,1e-9)**.7*max(ev,1e-9)**.3)
        output.append(q)
    return output
