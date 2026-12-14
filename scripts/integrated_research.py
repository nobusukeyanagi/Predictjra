"""Round-boundary integration of expanded index/raw candidates with legacy search."""
from collections import defaultdict
import gzip,json,subprocess
from pathlib import Path
from time import perf_counter
from core.policy import CATEGORY_SIZE, GROUP_SIZE, SPLIT_INDEX_EVOLUTION_START, PAIRED_INDEX_START
from core.index_score_cache import effective_model_config, effective_index_identifier

def evolve_config(parent,seed,profile=None):
    """Mutate a research-ranked model while retaining its useful settings."""
    import copy,random
    import raw_racing_research as raw
    rng=random.Random(seed+49109)
    donor=raw.configuration(seed)
    cfg=copy.deepcopy(donor)
    cfg.update(copy.deepcopy(parent))
    cfg["index"]={**donor["index"],**copy.deepcopy(parent.get("index",{}))}
    cfg.setdefault("source","raw")
    # Ensure an actual learning parameter changes; an unused index parameter
    # alone would be a nominally different but identical raw-only model.
    keys=("window","refit","regularization") if cfg.get("algorithm")=="logistic" else ("window","refit","leaves","iterations","regularization")
    choices={"window":(22000,40000,60000,90000),"refit":(8,12,16),
             "leaves":(8,12,18,24),"iterations":(55,75,100),"regularization":(7,12,20)}
    if profile=="local":
        key=rng.choice(keys)
        cfg[key]=rng.choice([v for v in choices[key] if v!=cfg[key]])
        return cfg
    key=rng.choice(("window","refit")) if profile=="adaptive" else rng.choice(keys)
    cfg[key]=rng.choice([v for v in choices[key] if v!=cfg[key]])
    for key in ("featureMode","source","minWinRatio",*keys):
        if rng.random()<.18:cfg[key]=donor[key]
    for key in cfg["index"]:
        if rng.random()<.25:cfg["index"][key]=donor["index"][key]
    if profile=="simple":
        cfg["leaves"]=rng.choice((8,12))
        cfg["regularization"]=rng.choice((12,20))
        cfg["featureMode"]=rng.choice(("form","speed"))
    elif profile=="fusion":
        cfg["source"]=rng.choice(("hybrid","full","index-blend"))
    elif profile in ("algorithm","breakout"):
        cfg["algorithm"]=rng.choice([v for v in ("histogram","logistic","extra-trees") if v!=parent.get("algorithm","histogram")])
        if profile=="breakout":cfg.update(window=rng.choice((12000,30000,60000)),refit=rng.choice((8,12,16)),source=donor["source"],featureMode=donor["featureMode"],index=donor["index"])
        if cfg["algorithm"]=="extra-trees":cfg.update(window=min(cfg["window"],22000),refit=16)
        if cfg["algorithm"]=="logistic":cfg.update(window=min(cfg["window"],40000),refit=max(cfg["refit"],12))
    if all(cfg.get(k)==parent.get(k) for k in keys):
        key=rng.choice(keys);cfg[key]=rng.choice([v for v in choices[key] if v!=cfg[key]])
    return cfg

def evolve_policy(parent, seed):
    """Mutate selection only, independently of the learned model settings."""
    import copy, random
    rng = random.Random(seed)
    policy = copy.deepcopy(parent)
    policy.setdefault("edge", 0.)
    policy.setdefault("place", 0.)
    policy.setdefault("delta", 0)
    policy.setdefault("minWinRatio", .45)
    keys = ("edge", "place", "delta", "minWinRatio", "structure")
    for key in rng.sample(keys, 1 if rng.random() < .65 else 2):
        if key == "structure":
            structure = rng.choice([s for s in (None, "race-switch", "portfolio", "additive") if s != policy.get(key)])
            policy.pop("portfolioMix", None)
            if structure is None:
                policy.pop(key, None)
            else:
                policy[key] = structure
                if structure == "portfolio":
                    policy["portfolioMix"] = rng.choice((.35, .45, .55, .65, .75, .85))
        else:
            values = {"edge": [i/20 for i in range(21)],
                      "place": [i/20 for i in range(21)],
                      "delta": [-2, -1, 0, 1, 2],
                      "minWinRatio": [i/20 for i in range(4, 19)]}[key]
            policy[key] = rng.choice([v for v in values if v != policy[key]])
    return policy


def model_upgrade_slot(n):
    # Over nine rounds, every stable parent slot gets one model upgrade.
    return ((n-SPLIT_INDEX_EVOLUTION_START)//3) % 3


def split_index_evolution(plan, n, elites, seen, effective_seen, model_keys):
    """R189+: 24 selection-only, one model-only, two joint mutations."""
    import copy
    import raw_racing_research as raw
    import continuous_lab as lab
    from core.research_generation import parent_for_slot

    parents = []
    for slot in range(3):
        entry = parent_for_slot(elites, n, slot, plan.get("generationPolicy"))
        if entry:
            parent = entry["spec"]
        else:
            cfg = raw.configuration(n*1009+slot*10007+3)
            parent = {"family":"expanded", "config":cfg,
                      "policy":{"edge":.45, "place":.35, "delta":0, "minWinRatio":cfg["minWinRatio"]}}
        parents.append((entry, parent))
        model_keys.add(lab.sha(effective_model_config(parent["config"])))

    def available(spec, parent):
        key, identity = lab.spec_id(spec), effective_index_identifier(spec)
        return (key not in seen and identity not in effective_seen and
                identity != effective_index_identifier(parent))

    def record(spec, entry, parent, seed, mode):
        key, identity = lab.spec_id(spec), effective_index_identifier(spec)
        plan["specs"][key] = spec
        plan["categories"][key] = "index-evolve"
        plan["origins"][key] = "inherited" if entry else "bootstrap"
        plan["lineage"][key] = {
            "parentIds": [lab.spec_id(parent)] if entry else [],
            "generationSeed": seed,
            "changesFromParent": lab.theory.changes_from(parent,spec) if entry else {},
            "generationProfile": mode,
            "localPerturbation": bool(entry and mode == "index-only" and
                len(lab.theory.changes_from(parent["config"],spec["config"])) == 1)}
        seen.add(key)
        effective_seen.add(identity)

    # Each of the three selected parents keeps its exact model configuration.
    # Interleave each parent's quota only after deduplication.
    for slot, (entry, parent) in enumerate(parents):
        count = 0
        for attempt in range(4096):
            seed = n*1000003 + slot*100003 + attempt*17
            policy = evolve_policy(parent["policy"], seed+771)
            spec = {"family":"expanded", "config":copy.deepcopy(parent["config"]), "policy":policy}
            if policy == parent["policy"] or not available(spec,parent):
                continue
            record(spec,entry,parent,seed,"selection-only")
            count += 1
            if count == 8:
                break
        if count != 8:
            raise RuntimeError("Unable to generate eight distinct selection-only theories per parent")

    # Add exactly one distinct model, retaining its parent's original policy
    # for one controlled comparison and testing two policy mutations on it.
    slot = model_upgrade_slot(n)
    entry, parent = parents[slot]
    profiles = ("local","adaptive","simple","fusion","algorithm","breakout")
    for attempt in range(4096):
        seed = n*1000003 + 400009 + attempt*17
        profile = profiles[((n-SPLIT_INDEX_EVOLUTION_START)//9+attempt) % len(profiles)]
        cfg = evolve_config(parent["config"],seed,profile)
        if attempt % 5 == 4:
            cfg["raceClassMode"] = ("current","transition")[attempt % 2]
        if "minWinRatio" in parent["config"]:
            cfg["minWinRatio"] = parent["config"]["minWinRatio"]
        model = lab.sha(effective_model_config(cfg))
        if model in model_keys:
            continue
        fixed = {"family":"expanded","config":cfg,"policy":copy.deepcopy(parent["policy"])}
        if not available(fixed,parent):
            continue
        joint = []
        identities = {effective_index_identifier(fixed)}
        for probe in range(256):
            probe_seed = seed+771+probe*97
            policy = evolve_policy(parent["policy"],probe_seed)
            spec = {"family":"expanded","config":cfg,"policy":policy}
            identity = effective_index_identifier(spec)
            if policy == parent["policy"] or identity in identities or not available(spec,parent):
                continue
            identities.add(identity)
            joint.append((spec,probe_seed))
            if len(joint) == 2:
                break
        if len(joint) != 2:
            continue
        record(fixed,entry,parent,seed,"index-only")
        for spec,probe_seed in joint:
            record(spec,entry,parent,probe_seed,"joint")
        model_keys.add(model)
        break
    else:
        raise RuntimeError("Unable to generate a distinct upgraded expanded model and two policies")


def paired_index_candidates(plan,n,elites,seen,effective_seen):
    """Public R191+: three preserved, three improved, three fresh models."""
    import copy, random
    import raw_racing_research as raw
    import continuous_lab as lab
    from core.research_generation import parent_for_slot
    parents=[]
    model_keys=set()
    for slot in range(3):
        entry=parent_for_slot(elites,n,slot,plan.get("generationPolicy"))
        if entry:
            parent=entry["spec"]
        else:
            cfg=raw.configuration(n*1009+slot*10007+3)
            parent={"family":"expanded","config":cfg,"policy":{"edge":.45,"place":.35,"delta":0,"minWinRatio":cfg["minWinRatio"]}}
        parents.append((entry,parent))
        model_keys.add(lab.sha(effective_model_config(parent["config"])))

    def spec(cfg,policy):
        return {"family":"expanded","config":cfg,"policy":policy}

    def available(s, extra=()):
        return lab.spec_id(s) not in seen and effective_index_identifier(s) not in effective_seen and effective_index_identifier(s) not in extra

    def record(s,entry,parent,seed,mode,category):
        key=lab.spec_id(s)
        plan["specs"][key]=s
        plan["categories"][key]=category
        plan["origins"][key]="inherited" if entry else "fresh" if parent is None else "bootstrap"
        plan["lineage"][key]={"parentIds":[lab.spec_id(parent)] if entry else [],
            "generationSeed":seed,"generationProfile":mode,
            "changesFromParent":lab.theory.changes_from(parent,s) if entry else {},
            "localPerturbation":bool(entry and mode=="index-only" and len(lab.theory.changes_from(parent["config"],s["config"]))==1)}
        seen.add(key);effective_seen.add(effective_index_identifier(s))

    profiles=("local","adaptive","simple","fusion","algorithm","breakout")
    for slot,(entry,parent) in enumerate(parents):
        pc,pp=parent["config"],parent["policy"]
        # Six maintained policies; five of these also run on the upgraded
        # model. The sixth upgraded theory keeps the original parent policy.
        preserved=[]
        ids={effective_index_identifier(parent)}
        for probe in range(4096):
            seed=n*1000003+slot*100003+probe*17
            policy=evolve_policy(pp,seed+771)
            s=spec(copy.deepcopy(pc),policy)
            if policy==pp or not available(s,ids):continue
            ids.add(effective_index_identifier(s));preserved.append((s,seed))
            if len(preserved)==6:break
        if len(preserved)!=6:raise RuntimeError("Unable to generate six distinct preserved-model theories")
        for s,seed in preserved:record(s,entry,parent,seed,"selection-only","index-evolve")
        for attempt in range(4096):
            seed=n*1000003+400009+slot*100003+attempt*17
            profile=profiles[((n-PAIRED_INDEX_START)+slot+attempt)%len(profiles)]
            cfg=evolve_config(pc,seed,profile)
            if attempt%5==4:cfg["raceClassMode"]=("current","transition")[attempt%2]
            if "minWinRatio" in pc:cfg["minWinRatio"]=pc["minWinRatio"]
            model=lab.sha(effective_model_config(cfg))
            if model in model_keys:continue
            variants=[spec(cfg,copy.deepcopy(pp))]+[spec(cfg,copy.deepcopy(s["policy"])) for s,_ in preserved[:5]]
            identities={effective_index_identifier(s) for s in variants}
            if len(identities)!=6 or not all(available(s) for s in variants):continue
            for i,s in enumerate(variants):record(s,entry,parent,seed,"index-only" if i==0 else "joint","index-evolve")
            model_keys.add(model);break
        else:raise RuntimeError("Unable to generate distinct paired improved model")

    for slot in range(3):
        for attempt in range(4096):
            seed=n*1009+900001+slot*10007+attempt*17
            cfg=raw.configuration(seed+1)
            algorithm=("histogram","logistic","extra-trees")[(n+slot+1)%3]
            if algorithm!="histogram":
                cfg["algorithm"]=algorithm
                cfg["window"]=min(cfg["window"],22000 if algorithm=="extra-trees" else 40000)
                cfg["refit"]=16 if algorithm=="extra-trees" else max(cfg["refit"],12)
            if slot==1:cfg["raceClassMode"]="current"
            elif slot==2:cfg["raceClassMode"]="transition"
            model=lab.sha(effective_model_config(cfg))
            if model in model_keys:continue
            rng=random.Random(seed+771)
            # Rotate the omitted place coefficient; all nine grid pairs are
            # covered over three rounds, with six policies per fresh model.
            places=[p for i,p in enumerate((0.,.35,.7)) if i!=(n+slot)%3]
            variants=[]
            for edge in (0.,.45,.7):
                for place in places:
                    policy={"edge":edge,"place":place,"delta":rng.choice((-1,0,1)),"minWinRatio":cfg["minWinRatio"]}
                    if slot and len(variants)%2:
                        policy["structure"]=("race-switch","portfolio","additive")[(n+slot+len(variants))%3]
                        if policy["structure"]=="portfolio":policy["portfolioMix"]=rng.choice((.45,.65,.85))
                    variants.append(spec(cfg,policy))
            if len({effective_index_identifier(s) for s in variants})!=6 or not all(available(s) for s in variants):continue
            for s in variants:record(s,None,None,seed,"fresh","index-explore")
            model_keys.add(model);break
        else:raise RuntimeError("Unable to generate six distinct fresh-model theories")


def add_candidates(plan,state,commit,load,parents=None,seen=None,effective_seen=None):
    import random
    import raw_racing_research as raw
    import continuous_lab as lab
    plan["rawCommit"]=commit
    plan["researchMode"]="integrated-v3"
    categories=plan.setdefault("categories",{})
    origins=plan.setdefault("origins",{})
    lineages=plan.setdefault("lineage",{})
    seen=set(seen or ())|set(plan["specs"])
    effective_seen=set(effective_seen or ())
    effective_seen.update(effective_index_identifier(s) for s in plan["specs"].values() if s.get("family")=="expanded")
    parents=parents or {}
    n=state["round"]
    from core.research_generation import parent_for_slot,shared_parents,generalization_enabled
    generalized=bool(plan.get("generationPolicy"))
    breakthrough=generalization_enabled(plan.get("generationPolicy"))
    shared=shared_parents(plan.get("generationPolicy"))
    from core.research_generation import NINE_PARENT_VERSION
    nine=plan.get("generationPolicy")==NINE_PARENT_VERSION
    size=plan.get("categorySize",27 if nine else CATEGORY_SIZE)
    group=plan.get("groupSize",9 if nine else GROUP_SIZE)
    if nine and n >= PAIRED_INDEX_START:
        paired_index_candidates(plan,n,parents.get("index",[]),seen,effective_seen)
        return
    # Three models x eight policies in each index lineage. Exploration
    # alternates 1:2 and 2:1 inherited:fresh model slots (12/12 on average).
    inherited_explore=0 if shared else 1+n%2
    model_keys=set()
    for cat_no,category in enumerate(("index-evolve","index-explore")):
        elites=parents.get("index" if shared else category,[])
        if nine and n >= SPLIT_INDEX_EVOLUTION_START and category == "index-evolve":
            split_index_evolution(plan,n,elites,seen,effective_seen,model_keys)
            continue
        for slot in range(size//group):
            inherit=category=="index-evolve" or slot<inherited_explore
            entry=(parent_for_slot(elites,n,slot,plan.get("generationPolicy")) if generalized else elites[(n+slot)%len(elites)]) if inherit and elites else None
            parent=entry["spec"] if entry else None
            stalled=plan.get("stagnation",{}).get(category,{}).get("stalled",False)
            profile=("local","algorithm","breakout")[slot] if breakthrough and inherit and stalled else ("local",("algorithm" if breakthrough and n%2 else "adaptive"),("fusion" if n%2 else "simple"))[slot] if generalized and inherit else "fresh" if generalized else None
            for attempt in range(128):
                seed=n*1009+cat_no*100003+slot*10007+attempt*17
                if inherit:
                    cfg=evolve_config(parent["config"] if parent else raw.configuration(seed+3),seed,profile)
                else:
                    cfg=raw.configuration(seed+1)
                    if breakthrough:
                        algorithm=("histogram","logistic","extra-trees")[(n+slot+cat_no)%3]
                        if algorithm!="histogram":
                            cfg["algorithm"]=algorithm
                            cfg["window"]=min(cfg["window"],22000 if algorithm=="extra-trees" else 40000)
                            cfg["refit"]=16 if algorithm=="extra-trees" else max(cfg["refit"],12)
                # Keep one comparison model per lineage; introduce pre-race
                # class and class-transition features in the other two models.
                if slot==0:cfg.pop("raceClassMode",None)
                elif slot==1:cfg["raceClassMode"]="current"
                elif slot==2:cfg["raceClassMode"]="transition"
                # Exclude duplicate *model* settings even if policies differ.
                model_key=lab.sha(effective_model_config(cfg))
                if model_key in model_keys:continue
                rng=random.Random(seed+771)
                edges=(0.,.45,.7) if nine else (0.,.2,.45,.7)
                places=(0.,.35,.7) if nine else (0.,.35)
                grid=[{"edge":e,"place":p,"delta":delta} for e in edges for p in places for delta in (-1,0,1)]
                # Cover all eight edge/place pairs; vary delta, and preserve
                # the parent's policy pair and delta when possible.
                pp=parent.get("policy",{}) if parent else {}
                policies=[]
                for edge in edges:
                    for place in places:
                        choices=[p for p in grid if p["edge"]==edge and p["place"]==place]
                        preferred=next((p for p in choices if p["edge"]==pp.get("edge") and p["place"]==pp.get("place") and p["delta"]==pp.get("delta")),None)
                        policy={**(preferred or rng.choice(choices)),"minWinRatio":cfg["minWinRatio"]}
                        if breakthrough and (slot!=0 or stalled) and len(policies)%2==1:
                            policy["structure"]=("race-switch","portfolio","additive")[(n+slot+len(policies))%3]
                            if policy["structure"]=="portfolio":policy["portfolioMix"]=rng.choice((.45,.65,.85))
                        policies.append(policy)
                specs=[{"family":"expanded","config":cfg,"policy":p} for p in policies]
                candidates={lab.spec_id(spec):spec for spec in specs}
                identities={effective_index_identifier(spec) for spec in specs}
                if len(candidates)!=group or len(identities)!=group or set(candidates)&seen or identities&effective_seen:continue
                plan["specs"].update(candidates)
                categories.update({k:category for k in candidates})
                origins.update({k:("inherited" if parent else "bootstrap") if inherit else "fresh" for k in candidates})
                for k,spec in candidates.items():
                    lineages[k]={"parentIds":[lab.spec_id(parent)] if parent else [],
                                 "generationSeed":seed,
                                 "changesFromParent":lab.theory.changes_from(parent,spec) if parent else {},
                                 "generationProfile":profile or "legacy",
                                 "localPerturbation":bool(profile=="local" and parent and spec["policy"]==parent.get("policy") and len(lab.theory.changes_from(parent["config"],cfg))==1)}
                seen.update(candidates);effective_seen.update(identities);model_keys.add(model_key)
                break
            else:raise RuntimeError("Unable to generate distinct "+category+" model")

def advance_expanded(state,plan,read_year,root,directory,max_groups=None,group_key=None):
    """Persist each completed model immediately; resume without repeating it."""
    import raw_racing_research as raw
    from continuous_lab import sha,load,write
    specs={k:v for k,v in plan["specs"].items() if v.get("family")=="expanded" and k not in plan.get("controlEvents",{})}
    path=directory/"expanded.json"
    identity=sha([plan["sourceCommit"],plan["rawCommit"],specs])
    saved=load(path,{})
    if saved.get("identity")!=identity:saved={"identity":identity,"records":{}}
    records=saved["records"]
    capture=plan.get("researchManifest",{}).get("version",1)>=2
    evidence=saved.setdefault("predictionFingerprints",{}) if capture else {}
    from core.research_generation import generalization_enabled
    sample_enabled=generalization_enabled(plan.get("generationPolicy"))
    samples=saved.setdefault("predictionSamples",{}) if sample_enabled else {}
    groups=defaultdict(list)
    for k,s in specs.items():
        groups[json.dumps(s["config"],sort_keys=True)].append((k,s))
    pending=[(cfg,items) for cfg,items in groups.items() if not all(k in records and (not capture or k in evidence) for k,_ in items)]
    if group_key is not None:
        selected=[(cfg,items) for cfg,items in groups.items() if sha(json.loads(cfg))==group_key]
        if len(selected)!=1:raise ValueError("Unknown expanded model group")
        pending=[(cfg,items) for cfg,items in pending if sha(json.loads(cfg))==group_key]
    if not pending:return set(records)==set(specs) if group_key is not None else True
    days={d["date"]:d["races"] for y in state["years"] for d in read_year(plan["sourceCommit"],y)}
    from core.frozen_raw_days import reader
    raw_day=reader(root,plan["rawCommit"]) if plan.get("researchManifest",{}).get("version",1)>=2 else None
    if raw_day is None:
        # Legacy checkpoints keep their original input semantics.
        def raw_day(day):
            rel=f"data/history_cache/raw_racing/days/{day[:4]}/{day}.json.gz"
            p=subprocess.run(["git","show",plan["rawCommit"]+":"+rel],cwd=root,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
            if p.returncode==0:return json.loads(gzip.decompress(p.stdout))
            if int(day[:4])<2022:
                import raw_racing_data as facts
                rel=f"data/history_cache/research_extension/{day[:4]}/pairs/{day}.json"
                p=subprocess.run(["git","show",plan["rawCommit"]+":"+rel],cwd=root,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
                if p.returncode==0:return {rid:{"rows":facts.csv_rows(pair["result"]),"sources":[pair["source"]]} for rid,pair in json.loads(p.stdout).items()}
            return {}
    score_cache=None
    runtime=plan.get("researchManifest",{}).get("runtime")
    if runtime:
        from core.index_score_cache import raw_snapshot_identity
        score_cache={"directory":root/".ci-index-scores",
                     "rawIdentity":raw_snapshot_identity(root,plan["rawCommit"]),
                     "gradeIdentity":raw_snapshot_identity(root,plan["rawCommit"],include_grades=True) if any(s["config"].get("raceClassMode") for s in specs.values()) else None,
                     "runtime":runtime}
    for cfg,items in pending[:max_groups]:
        started=perf_counter()
        from core.prediction_fingerprint import PredictionFingerprint
        fingerprints=defaultdict(PredictionFingerprint)
        from core.research_sample import sample_race,sample_pick
        from core.policy import research_year
        observed=defaultdict(list)
        def observe(i,day,rid,pick):
            fingerprints[(i,day[:4])].add(day,rid,pick)
            if sample_enabled and research_year(day[:4]) and sample_race(rid):observed[(i,day[:4])].append(sample_pick(pick))
        result=raw.evaluate_config(json.loads(cfg),[s["policy"] for _,s in items],days=days,read_day=raw_day,score_cache=score_cache,prediction_sink=observe if capture else None)
        elapsed=perf_counter()-started
        assert len(result)==len(items)
        for i,((k,_),r) in enumerate(zip(items,result)):
            records[k]=r["years"]
            if sample_enabled:samples[k]={str(y):"".join(observed[(i,str(y))]) for y in state["years"] if research_year(y)}
            if capture:
                evidence[k]={str(y):fingerprints[(i,str(y))].value() for y in state["years"]}
                assert all(evidence[k][y]["races"]==v["raw_probability"]["n"] for y,v in r["years"].items())
        write(path,saved)
        print("INDEX CHECKPOINT",len(records),"/",len(specs),flush=True)
        print("RESEARCH PERFORMANCE",json.dumps({"round":state.get("round"),"kind":"index",
            "category":plan.get("categories",{}).get(items[0][0]),"theories":len(items),
            "model":sha(json.loads(cfg))[:16],"days":len(days),"elapsedSeconds":round(elapsed,3)},sort_keys=True),flush=True)
    return set(records)==set(specs)

def merge_results(state,plan,reports,read_year,old,root,directory):
    from continuous_lab import load
    assert advance_expanded(state,plan,read_year,root,directory)
    saved=load(directory/"expanded.json",{})
    for k,years in saved["records"].items():
        for y in state["years"]:
            source=years[str(y)]
            base=reports[y]["totals"]["baseline"]
            # Reject mismatched race coverage or baseline, rather than mixing scores.
            assert all(source["baseline"][key]==value for key,value in base.items()),(k,y,"baseline mismatch")
            reports[y]["totals"][k]={key:source["raw_probability"][key] for key in base}
