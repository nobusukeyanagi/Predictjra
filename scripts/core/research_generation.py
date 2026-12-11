"""Research-only parent selection and search profiles; never a promotion score."""
import math
import random
from core.research_metrics import mean_roi, totals

VERSION = "generalization-v1"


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


def select_parents(entries, identity, limit=8):
    """Four score, two temporal, two diversity slots; no validation inputs."""
    ranked = sorted(entries, key=lambda e: (-e["score"], e["id"]))
    selected, used = [], set()
    def take(entry, role):
        key = identity(entry["spec"])
        if key in used:
            return False
        selected.append({**entry, "parentRole": role})
        used.add(key)
        return True
    for entry in ranked:
        if len(selected) >= min(4, limit):
            break
        take(entry, "score")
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
        if len(shortlist) >= 32:
            break
    while len(selected) < limit:
        remaining = [e for e in shortlist if identity(e["spec"]) not in used]
        if not remaining:
            break
        entry = max(remaining, key=lambda e: (
            min((distance(e["spec"], x["spec"]) for x in selected), default=1.),
            e["score"], e["id"]))
        take(entry, "diversity")
    return selected


def selection_candidates(round_no, attempt, batch, parents, count, origin, lineage):
    """Deterministic local probes, simple variants, cross-family and fresh search."""
    import theory_lab as theory
    seed = 63017 + round_no*100003 + attempt*1009 + batch*313
    rng = random.Random(seed)
    result = {}
    for i in range(count*8):
        profile = ("local", "simple", "broad", "local", "broad", "fusion")[i % 6] if parents else "fresh"
        original = parents[(i+attempt+round_no) % len(parents)] if parents else None
        if original is None:
            c = theory.genome({"family": rng.choice(theory.FAMILIES), "main": "balanced"})
            for key, (lo, hi) in theory.GENES.items():
                c[key] = round(rng.uniform(lo, hi), 2)
            c.update(pairMode=rng.choice(("joint", "independent")),
                     context=rng.choice(("none", "none", "distance", "surface", "field")),
                     danger=rng.choice((True, False)), delta=rng.choice((-1, 0, 1)))
            parent_ids = []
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
            elif profile == "simple":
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


def parent_for_slot(entries, round_no, slot):
    if not entries:
        return None
    role = ("score", "temporal", "diversity")[(slot + round_no) % 3]
    pool = [e for e in entries if e.get("parentRole") == role] or entries
    return pool[(round_no + slot) % len(pool)]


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
