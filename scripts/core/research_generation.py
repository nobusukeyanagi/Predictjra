"""Research-only parent selection and search profiles; never a promotion score."""
import math
import random
from core.research_metrics import mean_roi, totals

VERSION = "shared-parents-v4"
NINE_PARENT_VERSION = "shared-parents-v5"

def policy_for_round(round_no):
    from core.policy import NINE_PARENT_START
    return NINE_PARENT_VERSION if round_no >= NINE_PARENT_START else VERSION
PARENT_POOLS = ("selection", "index")

def shared_parents(policy):
    return policy in ("shared-parents-v3", VERSION, NINE_PARENT_VERSION)

def generalization_enabled(policy):
    return policy in ("generalization-v2", "shared-parents-v3", VERSION, NINE_PARENT_VERSION)
STALL_WINDOW = 8
STALL_GAIN = .25


def pooled_score(rows):
    if not rows:
        return None
    keys = ("win", "tri", "winStake", "triStake")
    if any(not isinstance(row, dict) or any(not isinstance(row.get(k), (int, float)) for k in keys) for row in rows):
        return None
    return mean_roi(totals({k: sum(row[k] for row in rows) for k in keys}))


def temporal_profile(record, years):
    """Expanding earlier-year / next-year research-only blocks.

    Predictions were already walk-forward. These are retrospective internal
    robustness diagnostics, not independent or nested out-of-sample estimates.
    Never read check-period results, capped payouts or hit rate.
    """
    years = sorted(set(map(int, years)))
    annual = record.get("yearly", {})
    folds = []
    for i in range(1, len(years)):
        before = pooled_score([annual.get(str(y)) for y in years[:i]])
        after = pooled_score([annual.get(str(years[i]))])
        if before is None or after is None:
            return None
        folds.append({"earlierYears": years[:i], "laterYear": years[i],
                      "earlierScore": before, "laterScore": after})
    if not folds:
        return None
    return {"score": sum(min(f["earlierScore"], f["laterScore"]) for f in folds) / len(folds),
            "folds": folds, "method": "expanding-research-years-v1"}


def _flat(value, prefix=""):
    if isinstance(value, dict):
        return {k: v for name, item in value.items() for k, v in _flat(item, prefix + "/" + name).items()}
    if isinstance(value, (tuple, list)):
        return {k: v for i, item in enumerate(value) for k, v in _flat(item, prefix + "/" + str(i)).items()}
    return {prefix: value}


def signature(spec):
    if spec.get("family") == "expanded":
        from core.index_score_cache import effective_model_config
        return _flat(effective_model_config(spec["config"]))
    spec = dict(spec)
    if spec.get("pairMode") == "independent":
        for key in ("jointPower", "marketPower"):
            spec.pop(key, None)
    if spec.get("edgePower") == 0:
        spec.pop("context", None)
    return _flat(spec)


def distance(a, b):
    a, b = signature(a), signature(b)
    keys = set(a) | set(b)
    def delta(k):
        x, y = a.get(k), b.get(k)
        if type(x) in (int, float) and type(y) in (int, float):
            return abs(x-y) / max(abs(x)+abs(y), 1e-9)
        return float(x != y)
    return sum(delta(k) for k in keys) / max(1, len(keys))


def stagnation(reports, categories, years, snapshot=None):
    comparable = sorted([r for r in reports if r.get("developmentYears")==list(years)
                         and (not snapshot or r.get("researchManifest",{}).get("historicalFingerprint")==snapshot)],
                        key=lambda r:r["round"])[-STALL_WINDOW:]
    result={}
    for category in categories:
        scores=[]
        for r in comparable:
            values=[mean_roi(totals(x.get("development"))) for x in r.get("ranked",[]) if x.get("category")==category]
            scores.append(max((v for v in values if v is not None),default=None))
        result[category]={"stalled":len(scores)==8 and None not in scores and max(scores[4:])-max(scores[:4])<STALL_GAIN,
                          "scores":scores,"window":STALL_WINDOW,"minGain":STALL_GAIN}
    return result


def prediction_key(record, years):
    evidence=record.get("predictionFingerprints",{})
    hashes=[evidence.get(str(y),{}).get("sha256") for y in years]
    return "|".join(hashes) if hashes and all(hashes) else None


def prediction_distance(a,b):
    x,y=a.get("sample"),b.get("sample")
    if not x or not y or not a.get("snapshot") or a["snapshot"]!=b.get("snapshot") or set(x)!=set(y):
        return None
    if any(len(x[k])!=len(y[k]) or len(x[k])%12 for k in x):
        return None
    pairs=[(x[k][j:j+12],y[k][j:j+12]) for k in x for j in range(0,len(x[k]),12)]
    return sum(v!=w for v,w in pairs)/len(pairs) if len(pairs)>=20 else None


def diversity_distance(a,b):
    d=distance(a["spec"],b["spec"])
    observed=prediction_distance(a,b)
    return d if observed is None else (d+observed)/2


def better_exploration(previous, entry):
    """Keep the best explicitly recorded exploration result, research-only."""
    if not entry or entry.get("category") not in ("selection-explore", "index-explore"):
        return previous
    if not previous or (-entry["score"],entry["id"])<(-previous["score"],previous["id"]):
        return entry
    if entry["id"]==previous["id"] and entry["score"]==previous["score"]:
        return {**previous,**{k:v for k,v in entry.items() if v is not None}}
    return previous


def select_parents(entries, identity, limit=8, exploration_best=None):
    """Three unrestricted score slots, one historical exploration priority,
    two temporal and two diversity slots; no validation inputs.
    """
    ranked = sorted(entries, key=lambda e: (-e["score"], e["id"]))
    selected, used, predictions = [], set(), set()
    def pkey(e):
        return (e["snapshot"],e["predictionKey"]) if e.get("snapshot") and e.get("predictionKey") else None
    def available(e):
        return identity(e["spec"]) not in used and (pkey(e) is None or pkey(e) not in predictions)
    def take(entry, role):
        if not available(entry):return False
        selected.append({**entry, "parentRole": role})
        used.add(identity(entry["spec"]))
        if pkey(entry) is not None:predictions.add(pkey(entry))
        return True
    for entry in ranked:
        if len(selected) >= min(3, limit):
            break
        take(entry, "score")
    # The historical exploration leader is held even if it fell out of the
    # preceding parent pool. If it already occupies a common slot (or an
    # equivalent model/prediction does), retain the ordinary fourth score slot.
    best=exploration_best
    for entry in ranked:
        best=better_exploration(best,entry)
    if len(selected)<min(4,limit) and best is not None:
        take(best,"score")
    for entry in ranked:
        if len(selected)>=min(4,limit):
            break
        take(entry,"score")
    def robustness(e):
        t = e.get("temporal")
        if not t:
            return -math.inf
        # Only actual comparable local experiments affect this parent slot.
        # The published research score and champion are unchanged.
        return t["score"] - min(15., e.get("neighborGap", 0.)) / 2
    temporal = sorted(ranked, key=lambda e: (-robustness(e), -e["score"], e["id"]))
    for entry in temporal:
        if len(selected) >= min(6, limit):
            break
        if entry.get("temporal"):
            take(entry, "temporal")
    # Keep diversity within a competitive shortlist of distinct models.
    shortlist = []
    keys = set()
    for entry in ranked:
        key = identity(entry["spec"])
        if key in keys:
            continue
        keys.add(key)
        shortlist.append(entry)
        if len(shortlist) >= 64:
            break
    while len(selected) < limit:
        remaining = [e for e in shortlist if available(e)]
        if not remaining:
            break
        entry = max(remaining, key=lambda e: (
            min((diversity_distance(e, x) for x in selected), default=1.),
            e["score"], e["id"]))
        take(entry, "diversity")
    return selected


def select_nine_parents(entries, identity, *, presorted=False):
    """Three roles, each with two evolution and one exploration slots."""
    ranked=list(entries) if presorted else sorted(entries,key=lambda e:(-e["score"],e["id"],e.get("category") or ""))
    identities={}
    def model_identity(e):
        key=e["id"]
        if key not in identities:identities[key]=identity(e["spec"])
        return identities[key]
    selected=[];used=set();predictions=set()
    def pkey(e):
        return (e["snapshot"],e["predictionKey"]) if e.get("snapshot") and e.get("predictionKey") else None
    def available(e):
        return model_identity(e) not in used and (pkey(e) is None or pkey(e) not in predictions)
    def origin(e):
        return (e.get("category") or "").rsplit("-",1)[-1]
    def robustness(e):
        return e["temporal"]["score"]-min(15.,e.get("neighborGap",0.))/2
    short={}
    for kind in ("evolve","explore"):
        seen=set();items=[]
        for e in ranked:
            k=model_identity(e)
            if origin(e)!=kind or k in seen:continue
            seen.add(k);items.append(e)
            if len(items)==64:break
        short[kind]=items
    for role in ("score","temporal","diversity"):
        for slot in range(3):
            kind="explore" if slot==2 else "evolve"
            source=short[kind] if role=="diversity" else ranked
            candidates=[e for e in source if origin(e)==kind and available(e) and (role!="temporal" or e.get("temporal"))]
            if not candidates:
                candidates=[e for e in ranked if available(e) and (role!="temporal" or e.get("temporal"))]
            if not candidates and role=="temporal":
                candidates=[e for e in ranked if available(e)]
            if not candidates:continue
            if role=="score":entry=candidates[0]
            elif role=="temporal":entry=max(candidates,key=lambda e:(robustness(e) if e.get("temporal") else -math.inf,e["score"],e["id"]))
            else:entry=max(candidates,key=lambda e:(min((diversity_distance(e,x) for x in selected),default=1.),e["score"],e["id"]))
            selected.append({**entry,"parentRole":role,"parentSlot":slot})
            used.add(model_identity(entry))
            if pkey(entry) is not None:predictions.add(pkey(entry))
    return selected


def selection_candidates(round_no, attempt, batch, parents, count, origin, lineage, *, stalled=False, first_parent=None):
    """Deterministic local probes, simple variants, cross-family and fresh search."""
    import theory_lab as theory
    seed = 63017 + round_no*100003 + attempt*1009 + batch*313
    rng = random.Random(seed)
    result = {}
    for i in range(count*8):
        profiles=("local","breakout","structural","fusion","breakout","structural") if stalled else ("local","simple","broad","local","structural","fusion","breakout","local")
        profile = profiles[i % len(profiles)] if parents else "fresh"
        original = (first_parent if first_parent is not None else parents[(i+attempt+round_no) % len(parents)]) if parents else None
        if original is None:
            c = theory.genome({"family": rng.choice(theory.FAMILIES), "main": "balanced"})
            for key, (lo, hi) in theory.GENES.items():
                c[key] = round(rng.uniform(lo, hi), 2)
            c.update(pairMode=rng.choice(("joint", "independent")),
                     context=rng.choice(("none", "none", "distance", "surface", "field")),
                     danger=rng.choice((True, False)), delta=rng.choice((-1, 0, 1)))
            parent_ids = []
            if i%4!=0:
                c["structure"]=("additive","race-switch","portfolio")[i%3]
                if c["structure"]=="portfolio":c["portfolioMix"]=rng.choice((.35,.55,.75,.9))
        else:
            c = theory.genome(original)
            parent_ids = [theory.identifier(original)]
            if profile == "local":
                active = [k for k in theory.GENES if c["pairMode"] == "joint" or k not in ("jointPower", "marketPower")]
                key = rng.choice(active)
                lo, hi = theory.GENES[key]
                choices = [round(min(hi, max(lo, c[key]+d)), 2) for d in (-.15, -.1, -.05, .05, .1, .15)]
                choices = sorted(set(choices)-{c[key]})
                if not choices:
                    continue
                c[key] = rng.choice(choices)
            elif profile in ("breakout","structural"):
                other=rng.choice(parents);donor=theory.genome(other)
                parent_ids.append(theory.identifier(other))
                for key in rng.sample(list(theory.GENES),rng.randint(5,len(theory.GENES)) if profile=="breakout" else 3):
                    lo,hi=theory.GENES[key]
                    c[key]=round(rng.uniform(lo,hi) if profile=="breakout" else min(hi,max(lo,(c[key]+donor[key])/2+rng.uniform(-.25,.25))),2)
                c.update(family=rng.choice(theory.FAMILIES),context=rng.choice(("none","distance","surface","field")),pairMode=rng.choice(("joint","independent")),danger=rng.choice((True,False)),delta=rng.choice((-1,0,1)),structure=rng.choice(("additive","race-switch","portfolio")))
                if c["structure"]=="portfolio":c["portfolioMix"]=rng.choice((.35,.55,.75,.9))
                else:c.pop("portfolioMix",None)
            elif profile == "simple":
                c.pop("structure",None);c.pop("portfolioMix",None)
                c["context"] = "none"
                c["pairMode"] = "independent"
                c["directPower"] = 0.
                c["edgePower"] = round(c["edgePower"]*.65, 2)
            elif profile == "fusion":
                # Existing ensemble blends independent index, component and market
                # models. Do not invent new inference semantics midstream.
                c["family"] = "ensemble"
                c["placePower"] = round(rng.uniform(.2, 1.2), 2)
                c["edgePower"] = round(rng.uniform(0., 1.2), 2)
                if stalled:c["structure"]="additive";c.pop("portfolioMix",None)
            else:
                other = rng.choice(parents)
                donor = theory.genome(other)
                parent_ids.append(theory.identifier(other))
                for key in theory.GENES:
                    if rng.random() < .45:
                        c[key] = donor[key]
                    lo, hi = theory.GENES[key]
                    if rng.random() < .5:
                        c[key] = round(min(hi, max(lo, c[key]+rng.uniform(-.3, .3))), 2)
                c["family"] = rng.choice(theory.FAMILIES)
                c["context"] = rng.choice(("none", "distance", "surface", "field"))
                c["pairMode"] = rng.choice(("joint", "independent"))
                c["delta"] = rng.choice((-1, 0, 1))
                c["danger"] = rng.choice((True, False))
        key = theory.identifier(c)
        if original is not None and theory.effective_identifier(c) == theory.effective_identifier(original):
            continue
        changes = theory.changes_from(original, c) if original else {}
        lineage[key] = {"parentIds": parent_ids, "generationSeed": seed,
                        "generationIndex": i, "generationProfile": profile,
                        "changesFromFirstSeed": changes,
                        "localPerturbation": profile == "local" and len(changes) == 1}
        result[key] = c
        if len(result) >= count:
            break
    return list(result.values())


def parent_for_slot(entries, round_no, slot, policy=None):
    if not entries:
        return None
    role = ("score", "temporal", "diversity")[(slot + round_no) % 3]
    pool = [e for e in entries if e.get("parentRole") == role] or entries
    # One slot per role each round. Rotate the parent within the role by
    # round, rather than by the moving slot index, so all four high-score
    # parents (including the exploration leader) get an opportunity.
    if policy==NINE_PARENT_VERSION:
        from core.policy import NINE_PARENT_START
        target=(round_no-NINE_PARENT_START+("score","temporal","diversity").index(role))%3
        return next((e for e in pool if e.get("parentSlot")==target),pool[target%len(pool)])
    index=round_no if policy==VERSION else round_no+slot
    return pool[index % len(pool)]


def local_evidence(plan, records, snapshot):
    """Compare one-parameter probes against parents on identical research data."""
    parents = plan.get("parentEvidence", {})
    out = []
    for record in records:
        lineage = plan.get("lineage", {}).get(record["id"], {})
        ids = lineage.get("parentIds", [])
        if not lineage.get("localPerturbation") or len(ids) != 1:
            continue
        parent = parents.get(ids[0], {})
        if not snapshot or parent.get("snapshot") != snapshot:
            continue
        if not isinstance(parent.get("score"), (int, float)):
            continue
        gap = record["score"] - parent["score"]
        out.append({"parentId": ids[0], "childId": record["id"], "scoreGap": gap})
    return out
