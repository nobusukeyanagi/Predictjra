"""Isolated v2 rule policy. No canonical state, judgment data or I/O.

The caller must supply prediction distances on identical, frozen research
coverage. Generation and selection are deliberately separate from settlement.
"""
from copy import deepcopy
from hashlib import sha256
import math
import random
import statistics
from .renewal_layout import fingerprint, ROLES, RESEARCH_YEARS, heat_for_round, period_research_score, ranked_rule_counts

VERSION = "renewal-rule-v2"
GROUPS = ("maintain", "improve", "deepen", "explore")
THRESHOLDS = {"improve": .01, "deepen": .05, "explore": .10}
# Each structural class receives 25% of the 20% structural component.
PARTS = ("coefficients", "formula", "selection", "combination")
COEFFICIENTS = {
    "winWeight": (0., 1.), "jointBlend": (0., 1.),
    "winCap": (1., 100.), "triCap": (1., 10000.),
}
CHOICES = {
    "formula": ("expected-return", "probability", "edge"),
    "selection": ("joint", "win-first", "top3-first"),
    "combination": ("mean", "minimum", "maximum"),
}
DEFAULT = {"kind": "shared-v2", "winWeight": .5, "jointBlend": .55,
           "winCap": None, "triCap": None, "formula": "expected-return",
           "selection": "joint", "combination": "mean"}

def canonical_rule(rule):
    """Upgrade a portable rule without changing its prediction semantics."""
    from .renewal_legacy_rules import KIND, NATIVE, wrap
    if rule.get("kind") in (*NATIVE,KIND):
        return wrap(rule)
    if set(rule) == {"winWeight", "winCap", "triCap"}:
        rule = {**DEFAULT, **rule}
    if set(rule) != set(DEFAULT) or rule["kind"] != "shared-v2":
        raise ValueError("unsupported common rule schema")
    result = dict(rule)
    for k, (lo, hi) in COEFFICIENTS.items():
        v = result[k]
        if v is None and k.endswith("Cap"):
            continue
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not lo <= v <= hi:
            raise ValueError("invalid rule coefficient: " + k)
        result[k] = float(v)
    for k, choices in CHOICES.items():
        if result[k] not in choices:
            raise ValueError("invalid rule structure: " + k)
    # Caps do not affect a pure probability objective.
    if result["formula"] == "probability":
        result["winCap"] = result["triCap"] = None
    return result

def rule_id(rule):
    from .renewal_legacy_rules import KIND, effective
    r=canonical_rule(rule)
    return fingerprint(effective(r) if r.get("kind")==KIND else r)

def fraction(v):
    if not isinstance(v, (int, float)) or not math.isfinite(v) or not 0 <= v <= 1:
        raise ValueError("invalid prediction distance")
    return float(v)

def structural_difference(left, right):
    a, b = canonical_rule(left), canonical_rule(right)
    from .renewal_legacy_rules import KIND, structural_difference as legacy_difference
    if a.get("kind")==KIND and b.get("kind")==KIND:
        return legacy_difference(a,b)
    if (a.get("kind")==KIND)!=(b.get("kind")==KIND):
        # Different rule grammars have no one-to-one coefficient mapping.
        return 1.
    def delta(k, lo, hi):
        x, y = a[k], b[k]
        if x is None or y is None:
            return float(x != y)
        return abs(x-y)/(hi-lo)
    active = [k for k in COEFFICIENTS if not (k.endswith("Cap") and a["formula"] == b["formula"] == "probability")]
    coeff = math.fsum(delta(k, *COEFFICIENTS[k]) for k in active)/len(active)
    return fraction((coeff + sum(a[k] != b[k] for k in CHOICES))/4)

def pair_originality(left, right, prediction_distance):
    return fraction(.2*structural_difference(left, right) + .8*fraction(prediction_distance))

def model_originality(structure_distance, prediction_distance):
    return fraction(.2*fraction(structure_distance) + .8*fraction(prediction_distance))

def sample_races(coverage):
    """Stable, outcome-blind annual 10% sample; no judgment years."""
    sample = {}
    for year in RESEARCH_YEARS:
        ids = list(coverage[str(year)])
        if not ids or len(set(ids)) != len(ids):
            raise ValueError("invalid research coverage")
        count = max(1, math.ceil(len(ids)*.1))
        sample[str(year)] = sorted(ids, key=lambda r: (sha256(str(r).encode()).digest(), str(r)))[:count]
    return sample

def mutate(base, rng, group, expanded=False):
    if group not in ("improve", "deepen"):
        raise ValueError("mutation needs a parent-local group")
    base = canonical_rule(base)
    from .renewal_legacy_rules import KIND, mutate as mutate_legacy
    if base.get("kind")==KIND:
        return mutate_legacy(base,rng,group,expanded)
    rule = dict(base)
    if group == "deepen":
        for k in rng.sample(list(CHOICES), rng.randint(1,2)):
            rule[k] = rng.choice([x for x in CHOICES[k] if x != rule[k]])
    keys = list(COEFFICIENTS)
    if rule["formula"] == "probability":
        keys = [k for k in keys if not k.endswith("Cap")]
    for k in rng.sample(keys, rng.randint(1,min(3,len(keys)))):
        lo, hi = COEFFICIENTS[k]
        old = rule[k]
        if k.endswith("Cap"):
            options = [None, lo, hi, round(rng.uniform(lo,hi),2)] if expanded or old is None else [None, max(lo,old*.8), min(hi,old*1.2)]
            rule[k] = rng.choice([v for v in options if v != old])
        else:
            scale = rng.uniform(.15,.65) if expanded else rng.uniform(.02,.15)
            options = [round(max(lo,old-(hi-lo)*scale),4),round(min(hi,old+(hi-lo)*scale),4)]
            rule[k] = rng.choice([v for v in options if v != old])
    return canonical_rule(rule)

def explore(rng):
    return canonical_rule({**DEFAULT,
        "winWeight": rng.randint(0,1000)/1000,
        "jointBlend": rng.randint(0,1000)/1000,
        "winCap": rng.choice([None, float(rng.randint(8,100))]),
        "triCap": rng.choice([None, float(rng.randint(500,10000))]),
        **{k:rng.choice(v) for k,v in CHOICES.items()}})

def generate_bank(round_no, parents, previous, distance, *, mutation=mutate, exploration=explore, ranked=None):
    """Create 12 rules. distance(a,b,stage) is the mean over 3 retained
    models and identical sampled/full research races, never judgment races.
    Bounded fallback fails closed if no genuinely different rule exists.
    """
    heat_for_round(round_no)
    if set(parents) != set(ROLES):
        raise ValueError("three parent roles required")
    sources = [canonical_rule(parents[r]) for r in ROLES] if ranked is None else [canonical_rule(r) for r in ranked]
    retain_count, evolve_count, explore_count = ranked_rule_counts(round_no)
    if len(sources)!=(3 if ranked is None else evolve_count) or len({rule_id(r) for r in sources})!=len(sources):
        raise ValueError("distinct rule sources required")
    retained = sources if ranked is None else sources[:retain_count]
    previous = [canonical_rule(r) for r in previous]
    prior_ids = {rule_id(r) for r in previous}
    bank = [{"group":"maintain","role":role,"rule":r,"id":rule_id(r),
             "actualGroup":"maintain","change":0.,"metThreshold":True}
            for role,r in zip(ROLES if ranked is None else tuple(str(i+1) for i in range(retain_count)),retained)]
    for group in (GROUPS[1:] if ranked is None else ("improve","explore")):
        for index in range(3 if ranked is None else (evolve_count if group=="improve" else explore_count)):
            parent = sources[index] if group != "explore" else None
            role = ROLES[index] if parent is not None and ranked is None else str(index+1)
            rng = random.Random(round_no*100003 + GROUPS.index(group)*1009 + index*31)
            fallback = (("improve","deepen") if index%2==0 else ("deepen","improve")) if ranked is not None and group=="improve" else (("improve","deepen","explore") if group == "improve" else ("deepen","explore") if group == "deepen" else ("explore",))
            chosen = None
            for actual in fallback:
                references = [parent] if actual != "explore" else retained + [x["rule"] for x in bank if x["actualGroup"]=="explore"]
                best = None
                forbidden = {x["id"] for x in bank}|prior_ids
                distinct = [x["rule"] for x in bank] + previous
                tested = set()
                def measure(candidate, refs, stage):
                    return min(fraction(distance(candidate,r,stage)) for r in refs)
                for attempt in range(10):
                    candidate = exploration(rng) if actual=="explore" else mutation(parent,rng,actual,attempt>=5)
                    candidate = canonical_rule(candidate)
                    key = rule_id(candidate)
                    if key in forbidden or key in tested:
                        continue
                    tested.add(key)
                    threshold = THRESHOLDS[actual]
                    sampled = measure(candidate,references,"sample")
                    # Full check is also used for a nonzero fallback, so an
                    # unlucky sample cannot establish full equivalence.
                    if sampled < threshold and attempt < 5:
                        continue
                    change = measure(candidate,references,"full")
                    # A nonzero difference on a strict subset proves full
                    # non-equivalence. Only zero on the sample requires the
                    # full duplicate check. Acceptance thresholds still use
                    # all research races and the same reference rules.
                    if change <= 0 or any(
                        fraction(distance(candidate,r,"sample")) == 0
                        and fraction(distance(candidate,r,"full")) == 0
                        for r in distinct
                    ):
                        continue
                    row = {"group":group,"role":role,"rule":candidate,"id":key,
                           "actualGroup":actual,"change":change,"metThreshold":change>=threshold}
                    if ranked is not None and parent is not None:row["parentRuleId"]=rule_id(parent)
                    if best is None or change > best["change"]:
                        best = row
                    if row["metThreshold"]:
                        break
                if best is not None:
                    chosen = best
                    break
            if chosen is None:
                raise ValueError("bounded generation exhausted: "+group+"/"+role)
            bank.append(chosen)
    if len(bank)!=12 or len({x["id"] for x in bank})!=12:
        raise ValueError("twelve distinct common rules required")
    return bank

def theory_number(model_group_index, model_role_index, rule_index):
    if not 0<=model_group_index<3 or not 0<=model_role_index<3 or not 0<=rule_index<12:
        raise ValueError("invalid model/rule slot")
    return model_group_index*36+rule_index*3+model_role_index+1

def select_parents(bank, results, incumbent, prediction_distance, *, initial=False, ranked=False, expected_models=9):
    """results[rule_id][model_id] = yearly totals. Research only.
    prediction_distance(a,b) is the full-coverage model mean.
    """
    rules = {r["id"]:canonical_rule(r["rule"]) for r in bank}
    if (len(rules)<3 if initial else len(rules)!=12) or len(rules)!=len(bank) or set(results)!=set(rules) or any(rule_id(r)!=k for k,r in rules.items()):
        raise ValueError("complete twelve-rule bank required")
    mids = set(next(iter(results.values())))
    if len(mids)!=expected_models or any(set(rows)!=mids for rows in results.values()):
        raise ValueError("identical model slots required")
    metrics = {}
    for k, rows in results.items():
        yearly = [period_research_score(rows[m],[y]) for m in sorted(mids) for y in RESEARCH_YEARS]
        high = max(period_research_score(rows[m],RESEARCH_YEARS) for m in mids)
        metrics[k] = {"score":high, "stability":statistics.fmean(yearly)-.5*statistics.pstdev(yearly)}
    selected = {}
    cache = {}
    def difference(a,b):
        key=tuple(sorted((a,b)))
        if key not in cache:
            cache[key]=fraction(prediction_distance(rules[a],rules[b]))
        return cache[key]
    if ranked:
        retained={r["id"] for r in bank if r["group"]=="maintain"}
        order=sorted(rules,key=lambda k:(-metrics[k]["score"],k not in retained,k))
        required=sum(r["group"]=="improve" for r in bank)
        distinct=[]
        for key in order:
            if all(difference(key,old)>0 for old in distinct):distinct.append(key)
            if len(distinct)==required:break
        if len(distinct)<required:raise ValueError("distinct ranked rules required")
        selected=dict(zip(ROLES,distinct[:3]))
        for k in distinct[:3]:metrics[k]["selectedMetric"]=metrics[k]["score"]
        return {"parents":{r:deepcopy(rules[k]) for r,k in selected.items()},
                "parentIds":selected,"metrics":metrics,"rankedRuleIds":distinct}
    for role in ROLES:
        used=list(selected.values())
        eligible=[k for k in rules if k not in used and all(difference(k,p)>0 for p in used)]
        if not eligible:
            raise ValueError("three predictively distinct parents required")
        def value(k):
            if role!="expansion":return metrics[k][role]
            originality=min(pair_originality(rules[k],rules[p],difference(k,p)) for p in used)
            return metrics[k]["score"]*(.5+.5*originality)
        old=incumbent.get(role)
        best=min(eligible,key=lambda k:(-value(k),k!=old,k))
        selected[role]=best
        metrics[best]["selectedMetric"]=value(best)
    return {"parents":{r:deepcopy(rules[k]) for r,k in selected.items()},
            "parentIds":selected,"metrics":metrics}
