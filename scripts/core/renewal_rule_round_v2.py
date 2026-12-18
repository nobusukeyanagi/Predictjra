"""Isolated shared-rule round planning and real research prediction distance.
Never writes canonical state. Old operational layout and boundary are unchanged.
"""
from copy import deepcopy
from functools import lru_cache
import math
from .renewal_generation import generate, model_id, theory_id
from .renewal_layout import GROUPS, ROLES, RESEARCH_YEARS, heat_for_round, fingerprint, period_research_score,model_count,CULTIVATION_START,CULTIVATION_ROLES,ranked_rule_counts
from .renewal_rule_policy import canonical_rule, rule_id, sample_races, generate_bank, theory_number, select_parents
from .renewal_worker import evaluate_model, predict_rules
from .renewal_boundary import validate_record
from select_renewal_parents import encode, rule_difference

VERSION="renewal-shared-round-v2"

def theories(model,rules):
    return [{"id":theory_id(model,r),"policy":deepcopy(r)} for r in rules]

def model_slots(round_no,parents,**kwargs):
    return generate(round_no,parents,models_only=True,**kwargs)

def build_layout(round_no,models,bank,*,single=False):
    count_models=model_count(round_no)
    count_theories=count_models*12
    if len(models)!=count_models or len({m["modelIdentity"] for m in models})!=count_models or len(bank)!=12 or len({r["id"] for r in bank})!=12:
        raise ValueError("distinct models and 12 distinct rules required")
    ranked=bank[0]["role"]=="1"
    expected=[(g,r) for g in GROUPS for r in ROLES]
    if round_no>=CULTIVATION_START:
        if not ranked or not single:raise ValueError("fixed cultivation requires single ranked layout")
        expected=expected[:6]
        extra=2
        for i,role in enumerate(CULTIVATION_ROLES):
            group=models[6+i]["group"]
            if group=="cultivate":expected.append((group,role))
            else:expected.append(("explore",str(extra)));extra+=1
        expected.append(("explore","1"))
    elif ranked:
        count=sum(m["group"]=="cultivate" for m in models)
        expected=expected[:6]+[("cultivate",str(i+1)) for i in range(count)]+[("explore",str(i+1)) for i in range(3-count)]
        if not single or count>2:raise ValueError("invalid cultivation allocation")
    if [(m["group"],m["role"]) for m in models]!=expected:
        raise ValueError("unexpected model slot order")
    rule_slots=([(g,str(i+1)) for g,n in zip(("maintain","improve","explore"),ranked_rule_counts(round_no)) for i in range(n)] if ranked else
        [(g,r) for g in ("maintain","improve","deepen") for r in ROLES]+[("explore",str(i)) for i in (1,2,3)])
    if [(r["group"],r["role"]) for r in bank]!=rule_slots:
        raise ValueError("unexpected rule slot order")
    if any(rule_id(r["rule"])!=r["id"] for r in bank):
        raise ValueError("wrong rule identity")
    result=[]
    for i,m in enumerate(models):
        if model_id(m["model"])!=m["modelIdentity"]:raise ValueError("wrong model identity")
        rows=[]
        for j,r in enumerate(bank):
            rows.append({"id":theory_id(m["model"],r["rule"]),"policy":deepcopy(r["rule"]),
                         "kind":"shared-v2","ruleId":r["id"],"ruleGroup":r["group"],
                         "ruleRole":r["role"],"number":i*12+j+1 if ranked else theory_number(i//3,i%3,j)})
        result.append({**deepcopy(m),"theories":rows})
    flat=[t for m in result for t in m["theories"]]
    if sorted(t["number"] for t in flat)!=list(range(1,count_theories+1)) or len({t["id"] for t in flat})!=count_theories:
        raise ValueError("invalid theory cardinality")
    return {"version":VERSION,"round":round_no,"heat":heat_for_round(round_no,single),"models":result,
            "ruleBank":deepcopy(bank),"theoryCount":count_theories,"categoryCounts":({g:12*sum(m["group"]==g for m in models) for g in ("maintain","improve","cultivate","explore")} if ranked else dict.fromkeys(GROUPS,36)),
            "commonRuleVersion":fingerprint([r["id"] for r in bank])}

def check_results(models,rules,workers,years,source,raw):
    mids={model_id(m):m for m in models}
    if len(mids)!=len(models) or len(mids) not in (9,12) or set(workers)!=set(mids):raise ValueError("complete distinct workers required")
    reference=None;snapshot=None;runtime=None
    for mid,worker in workers.items():
        if worker["modelId"]!=mid or worker["sourceCommit"]!=source or worker["rawCommit"]!=raw:
            raise ValueError("worker provenance mismatch")
        coverage=worker["coverage"]
        if set(coverage)!={str(y) for y in years} or any(not ids or len(ids)!=len(set(ids)) for ids in coverage.values()):
            raise ValueError("invalid worker coverage")
        if reference is None:reference=coverage;snapshot=worker["snapshot"];runtime=worker["runtime"]
        if coverage!=reference or worker["snapshot"]!=snapshot or worker["runtime"]!=runtime:
            raise ValueError("different frozen worker inputs")
        expected={theory_id(mids[mid],r) for r in rules}
        if set(worker["records"])!=expected:raise ValueError("incomplete worker result")
        for tid,row in worker["records"].items():
            validate_record(row,years,{y:len(ids) for y,ids in coverage.items()},snapshot)
            if row["id"]!=tid or row["coverage"]!=coverage or set(row["predictions"])!=set(coverage):
                raise ValueError("invalid record provenance")
            if any(len(row["predictions"][y])!=len(ids) for y,ids in coverage.items()):
                raise ValueError("incomplete prediction rows")
    return reference

def select_from_workers(bank,models,workers,*,years,source,raw,incumbent=None,initial=False):
    rules=[x["rule"] for x in bank]
    coverage=check_results(models,rules,workers,years,source,raw)
    ids=[model_id(m) for m in models]
    lookup={rule_id(r):r for r in rules}
    by_id={model_id(m):m for m in models}
    results={}
    for k,r in lookup.items():
        results[k]={mid:workers[mid]["records"][theory_id(by_id[mid],r)]["yearly"] for mid in ids}
    @lru_cache(None)
    def vectors(mid,key):
        data=workers[mid]["records"][theory_id(by_id[mid],lookup[key])]["predictions"]
        return encode([p for y in RESEARCH_YEARS for p in data[str(y)]])
    @lru_cache(None)
    def compare(a,b):
        return math.fsum(rule_difference(vectors(m,a),vectors(m,b)) for m in ids)/len(ids)
    return select_parents(bank,results,incumbent or {},lambda a,b:compare(*sorted((rule_id(a),rule_id(b)))),initial=initial,ranked=bank[0]["role"]=="1",expected_models=len(ids))

class DistanceOracle:
    """Generate score streams only once for each of 3 retained models.

    Cache compact encoded prediction vectors per rule and stage. Sample uses
    only the deterministic research subset, full uses every research race.
    """
    def __init__(self,models,rows,coverage):
        if len(models)!=3 or len(rows)!=3:raise ValueError("three retained models required")
        self.models=models;self.rows=rows
        self.sample=sample_races(coverage)
        self.rules={}
        ids=[str(r["raceId"]) for day,r,e,h in rows[0]]
        expected=[str(r) for y in RESEARCH_YEARS for r in coverage[str(y)]]
        if ids!=expected or any([str(r["raceId"]) for d,r,e,h in rs]!=expected for rs in rows):
            raise ValueError("score streams differ in ordered coverage")
        selected={str(r) for ids in self.sample.values() for r in ids}
        self.indices=[i for i,r in enumerate(expected) if r in selected]

    @lru_cache(maxsize=384)
    def vectors(self,mid,key,stage):
        rule=self.rules[key];rows=self.rows[mid]
        indices=range(len(rows)) if stage=="full" else self.indices
        picks=[]
        for i in indices:
            day,race,entry,hs=rows[i]
            p=predict_rules(self.models[mid],[rule],day,race,entry,hs)[0]
            picks.append([*p["axes"],*p["opponents"]])
        return encode(picks)

    @lru_cache(maxsize=8192)
    def compare(self,a,b,stage):
        return math.fsum(rule_difference(self.vectors(i,a,stage),self.vectors(i,b,stage)) for i in range(3))/3

    def __call__(self,a,b,stage):
        if stage not in ("sample","full"):raise ValueError("invalid distance stage")
        ka,kb=rule_id(a),rule_id(b)
        self.rules.setdefault(ka,deepcopy(a));self.rules.setdefault(kb,deepcopy(b))
        if ka==kb:return 0.
        return self.compare(*sorted((ka,kb)),stage)

def actual_bank(round_no,models,parents,previous,*,source,raw,root,cache,parallel=True,ranked=None):
    retained=[m["model"] for m in models[:3]]
    if parallel:
        from .renewal_rule_distance_v2 import ParallelOracle
        with ParallelOracle(retained,source=source,raw=raw,root=root,cache=cache) as oracle:
            bank=generate_bank(round_no,parents,previous,oracle,ranked=ranked)
            return bank,oracle.evidence()
    rules=[canonical_rule(parents[r]) for r in ROLES]
    rows=[];coverage=None
    for model in retained:
        stream=[]
        worker=evaluate_model(model,theories(model,rules),source_commit=source,raw_commit=raw,
                              years=RESEARCH_YEARS,root=root,cache=cache,
                              score_capture=lambda day,r,e,h:stream.append((day,r,e,h)))
        if coverage is None:coverage=worker["coverage"]
        if worker["coverage"]!=coverage:raise ValueError("retained model coverage mismatch")
        rows.append(stream)
    oracle=DistanceOracle(retained,rows,coverage)
    bank=generate_bank(round_no,parents,previous,oracle,ranked=ranked)
    # Evidence includes the sample identities; not target outcomes.
    return bank,{"coverage":fingerprint(coverage),"sample":fingerprint(oracle.sample),
                 "sampleCounts":{y:len(ids) for y,ids in oracle.sample.items()},
                 "distanceCache":oracle.compare.cache_info()._asdict()}

def summarize(layout,workers,*,source,raw,years,incumbent):
    models=[m["model"] for m in layout["models"]]
    bank=layout["ruleBank"]
    parents=select_from_workers(bank,models,workers,years=years,source=source,raw=raw,incumbent=incumbent)
    ranked=[]
    for m in layout["models"]:
        for t in m["theories"]:
            record=workers[m["modelIdentity"]]["records"][t["id"]]
            ranked.append({"number":t["number"],"id":t["id"],"modelId":m["modelIdentity"],
                           "ruleId":t["ruleId"],"modelGroup":m["group"],"ruleGroup":t["ruleGroup"],
                           "researchScore":period_research_score(record["yearly"],RESEARCH_YEARS)})
    ranked.sort(key=lambda x:(-x["researchScore"],x["id"]))
    return {"version":VERSION,"round":layout["round"],"heat":layout["heat"],"candidateCount":len(ranked),
            "ranked":ranked,"parentRules":parents,"productionPromoted":False}
