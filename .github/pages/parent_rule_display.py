"""Read-only Pages display adapter; deliberately outside the research runtime.
A rule's representative is its highest research-scoring model, with the
same model's judgment score. Parent selection metrics remain unchanged.
"""
import json,math,sys
from pathlib import Path
from core.renewal_envelope import read_envelope
from core.renewal_rule_policy import rule_id
from core.renewal_layout import period_research_score,ROLES

ROOT=Path(__file__).resolve().parents[2]
STORE=ROOT/"data/history_cache/continuous_lab"

def read(path):
    return json.loads(path.read_text(encoding="utf-8"))

def enrich(data,store=STORE):
    renewal=data.get("renewal") or {}
    parents=renewal.get("parentRules")
    if not parents:return
    seed=None
    for heat,roles in parents.items():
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
        if any(len(rows)!=9 or len({r["modelId"] for r in rows})!=9 for rows in grouped.values()):
            raise ValueError("incomplete rule/model results")
        for role,e in roles.items():
            rid=e["id"]
            if report["parentRules"]["parentIds"][role]!=rid:raise ValueError("invalid completed parent rule")
            best=min(grouped[rid],key=lambda r:(-r["score"],r["id"]))
            research=period_research_score(best["yearly"],report["developmentYears"])
            check=period_research_score(best["yearly"],report["checkYears"])
            if not math.isclose(research,best["score"],abs_tol=1e-9,rel_tol=0) or not math.isclose(research,report["parentRules"]["metrics"][rid]["score"],abs_tol=1e-9,rel_tol=0):
                raise ValueError("rule representative score mismatch")
            e.update(label=f"R{n}-{ids.index(rid)+1:02d}",researchScore=research,checkScore=check)
            print("PARENT RULE",heat,role,e["label"],round(research,4),round(check,4))
def main():
    path=Path(sys.argv[1]);data=read(path);enrich(data)
    path.write_text(json.dumps(data,ensure_ascii=False,separators=(",",":")),encoding="utf-8")
if __name__=="__main__":main()
