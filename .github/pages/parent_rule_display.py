"""Read-only Pages display adapter; deliberately outside the research runtime.
A rule's representative is its highest research-scoring model, with the
same model's judgment score. Parent selection metrics remain unchanged.
"""
import json,math,re,sys
from pathlib import Path
from core.renewal_envelope import read_envelope
from core.renewal_rule_policy import rule_id
from core.renewal_layout import period_research_score,ROLES,fingerprint,model_count,CULTIVATION_START,CULTIVATION_ROLES,ranked_rule_counts
from core.renewal_cultivation import cultivation_sources as fixed_sources

ROOT=Path(__file__).resolve().parents[2]
STORE=ROOT/"data/history_cache/continuous_lab"

def read(path):
    return json.loads(path.read_text(encoding="utf-8"))

def ranked_parent_source(roles):
    matches=[re.fullmatch(r"R(\d+)-(0[1-9]|1[0-2])",e["label"]) for e in roles.values()]
    if not matches or not all(matches) or len({m[1] for m in matches})!=1:
        raise ValueError("invalid ranked parent source labels")
    n=int(matches[0][1])
    count=ranked_rule_counts(n+1)[0]
    if set(roles)!=set(ROLES[:count]) or [roles[r]["rank"] for r in ROLES[:count]]!=list(range(1,count+1)):
        raise ValueError("invalid ranked parent roles")
    return n,count


def enrich(data,store=STORE):
    renewal=data.get("renewal") or {}
    parents=renewal.get("parentRules")
    if not parents:return
    seed=None
    for heat,roles in parents.items():
        ranked=all("rank" in e for e in roles.values())
        if ranked:
            n,count=ranked_parent_source(roles)
            for e in roles.values():e["sourceRound"]=n
        else:
            n=roles[ROLES[0]]["sourceRound"]
        if any(e["sourceRound"]!=n for e in roles.values()):raise ValueError("mixed parent rule rounds")
        report=read(store/"rounds"/str(n)/"report.json")
        if report.get("ruleMode")!="shared-v2":
            # Migration candidates were evaluated in the research years only.
            # They are not official twelve-slot rules; never invent labels or
            # judgment scores, or use the original v1 score as a substitute.
            if seed is None:
                seed=read_envelope(store/"renewal_rule_v2_seed.json.gz")
            sel=seed["selections"][heat]
            if seed["sources"][heat]["round"]!=n:raise ValueError("invalid initial source")
            for role,e in roles.items():
                if sel["parentIds"][role]!=e["id"]:raise ValueError("invalid initial parent")
                e.update(label="―",initial=True,researchScore=sel["metrics"][e["id"]]["score"],checkScore=None)
            continue
        plan=read(store/"rounds"/str(n)/"plan.json")
        bank=plan["ruleBank"]
        if plan["planIdentity"]!=report["planIdentity"] or plan["round"]!=n or report["round"]!=n or len(bank)!=12:
            raise ValueError("invalid completed rule report")
        ids=[r["id"] for r in bank]
        if len(set(ids))!=12:raise ValueError("duplicate rule slots")
        grouped={rid:[] for rid in ids}
        for row in report["ranked"]:
            key=rule_id(row["spec"]["rule"])
            grouped[key].append(row)
        if any(len(rows)!=model_count(n) or len({r["modelId"] for r in rows})!=model_count(n) for rows in grouped.values()):
            raise ValueError("incomplete rule/model results")
        if ranked:
            selection=report["parentRules"]
            incumbent=set(selection["parentIds"].values())
            order=selection.get("rankedRuleIds") or sorted(ids,key=lambda k:(-max(r["score"] for r in grouped[k]),k not in incumbent,k))
            if len(order)<count or len(set(order))!=len(order) or not set(order)<=set(ids):
                raise ValueError("invalid ranked rule evidence")
        for role,e in roles.items():
            rid=e["id"]
            expected=order[e["rank"]-1] if ranked else report["parentRules"]["parentIds"][role]
            if expected!=rid:raise ValueError("invalid completed parent rule")
            best=min(grouped[rid],key=lambda r:(-r["score"],r["id"]))
            research=period_research_score(best["yearly"],report["developmentYears"])
            check=period_research_score(best["yearly"],report["checkYears"])
            if not math.isclose(research,best["score"],abs_tol=1e-9,rel_tol=0) or not math.isclose(research,report["parentRules"]["metrics"][rid]["score"],abs_tol=1e-9,rel_tol=0):
                raise ValueError("rule representative score mismatch")
            e.update(label=f"R{n}-{ids.index(rid)+1:02d}",researchScore=research,checkScore=check)
            print("PARENT RULE",heat,role,e["label"],round(research,4),round(check,4))
def cultivation_sources(boundary):
    # Same ordering and exclusion as renewal_allocation.next_sources.
    occupied={p["modelId"] for rows in boundary["parents"].values() for p in rows}
    seen=set();sources=[]
    for row in sorted(boundary["ranked"],key=lambda e:(-e["researchScore"],e["id"])):
        mid=row["modelId"]
        if row["group"] not in ("cultivate","explore") or mid in occupied or mid in seen:continue
        sources.append(row);seen.add(mid)
        if len(sources)==2:break
    return sources

def completed_session(store,n):
    report=read(store/"rounds"/str(n)/"report.json")
    plan=read_envelope(store/"renewal_sessions"/str(n)/"plan.json.gz")
    boundary=read_envelope(store/"renewal_sessions"/str(n)/"boundary.json.gz")
    if (plan["round"]!=n or boundary["round"]!=n or report["round"]!=n
        or plan["identity"]!=report["planIdentity"]
        or plan["identity"]!=fingerprint({k:v for k,v in plan.items() if k!="identity"})):
        raise ValueError("invalid parent pool source")
    return plan,boundary

def cultivation_changes(plan,sources,previous_sources):
    """Compare direct cultivation lineage, not the identity of a mutated model.

    Any descendant of a previous cultivation source is unchanged, regardless
    of rank. A newly selected lineage is a replacement. Use the frozen plan,
    never infer from changing public theory numbers or similar scores.
    """
    models={m["modelIdentity"]:m for m in plan["layout"]["models"]}
    prior_ids={row["id"] for row in previous_sources}
    changes=[]
    for row in sources:
        model=models[row["modelId"]]
        if model["group"]!=row["group"] or model["group"] not in ("cultivate","explore"):
            raise ValueError("invalid cultivation source lineage")
        changes.append(model["group"]!="cultivate" or model["parentId"] not in prior_ids)
    return changes

def previous_models(plan,boundary,sources):
    """Represent every previous model by its best research theory.

    Use the completed session's model identities and verified next sources;
    never infer promotions from a change of rank, role or theory number.
    """
    n=plan["round"]
    models=plan["layout"]["models"]
    best={}
    for row in sorted(boundary["ranked"],key=lambda e:(-e["researchScore"],e["id"])):
        best.setdefault(row["modelId"],row)
    expected={m["modelIdentity"] for m in models}
    if boundary["round"]!=n or len(expected)!=model_count(n) or set(best)!=expected:
        raise ValueError("incomplete previous model representatives")
    maintain={e["modelId"] for entries in boundary["parents"].values() for e in entries}
    cultivate={e["modelId"] for e in (sources.values() if isinstance(sources,dict) else sources) if e is not None}
    if maintain & cultivate or not (maintain|cultivate)<=expected:
        raise ValueError("invalid next model selection")
    rows=[]
    for model in models:
        mid=model["modelIdentity"];group=model["group"];e=best[mid]
        if (e["group"]!=group or e["role"]!=model["role"]
            or not any(t["id"]==e["id"] and t["number"]==e["number"] for t in model["theories"])):
            raise ValueError("previous model representative mismatch")
        target="maintain" if mid in maintain else "cultivate" if mid in cultivate else None
        status="retired" if target is None else "continued" if target==group else "promoted"
        rows.append({"modelId":mid,"group":group,"theoryNumber":f'R{n}-{e["number"]:02d}',
                     "researchScore":e["researchScore"],"checkScore":e.get("validationScore"),
                     "status":status,"nextGroup":target})
    return rows

def annotate_pools(data,store=STORE):
    renewal=data.get("renewal") or {}
    start=renewal.get("allocationStart")
    if not isinstance(start,int) or not data.get("history"):return
    n=data["history"][-1]["round"]
    if n+1<start:return
    plan,boundary=completed_session(store,n)
    sources=cultivation_sources(boundary) if n+1<CULTIVATION_START else fixed_sources(n+1,boundary["parents"],boundary)
    renewal["previousModels"]=previous_models(plan,boundary,sources)
    previous_sources=[]
    if n>=start:
        _,prior=completed_session(store,n-1)
        if n>=CULTIVATION_START:
            previous_sources=fixed_sources(n,prior["parents"],prior)
            actual={m["role"]:m["parentId"] for m in plan["layout"]["models"] if m["group"]=="cultivate"}
            expected={r:e["id"] if e else None for r,e in previous_sources.items()}
            if actual!=expected:
                raise ValueError("previous fixed cultivation source mismatch")
        else:
            previous_sources=cultivation_sources(prior)
            actual=[m["parentId"] for m in plan["layout"]["models"] if m["group"]=="cultivate"]
            if actual!=[r["id"] for r in previous_sources]:
                raise ValueError("previous cultivation source mismatch")
    for role in ROLES:
        e=renewal["parents"][role][0]
        if e["modelId"]!=boundary["parents"][role][0]["modelId"]:
            raise ValueError("published parent model mismatch")
        e["changed"]=e["modelId"]!=plan["parents"][role][0]["modelId"]
    previous_rules=[r["id"] for r in plan["layout"]["ruleBank"] if r["group"]=="maintain"]
    for i,role in enumerate(ROLES[:ranked_rule_counts(n+1)[0]]):
        e=renewal["parentRules"]["A"][role]
        e["changed"]=i>=len(previous_rules) or e["id"]!=previous_rules[i]
    if n+1>=CULTIVATION_START:
        models={m["modelIdentity"]:m for m in plan["layout"]["models"]}
        renewal["cultivationParents"]=[]
        for role in CULTIVATION_ROLES:
            row=sources.get(role)
            if row is None:
                renewal["cultivationParents"].append({"slot":role,"theoryNumber":"新規" if role in sources else "探索補充"})
                continue
            m=models[row["modelId"]]
            changed=m["group"]!="cultivate" or (n>=CULTIVATION_START and m["parentId"] is None)
            renewal["cultivationParents"].append({"slot":role,
                "theoryNumber":f'R{n}-{row["number"]:02d}',"researchScore":row["researchScore"],
                "checkScore":row.get("validationScore"),"changed":changed})
    else:
        changes=cultivation_changes(plan,sources,previous_sources)
        renewal["cultivationParents"]=[
            {"theoryNumber":f'R{n}-{row["number"]:02d}',"researchScore":row["researchScore"],
             "checkScore":row.get("validationScore"),"changed":changed}
            for row,changed in zip(sources,changes)]
    print("PASS current cultivation sources and parent replacement flags",n+1,len(sources))

def main():
    path=Path(sys.argv[1]);data=read(path);enrich(data);annotate_pools(data)
    path.write_text(json.dumps(data,ensure_ascii=False,separators=(",",":")),encoding="utf-8")
if __name__=="__main__":main()

