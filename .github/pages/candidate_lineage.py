"""Public-only lineage from the immutable completed session, not current parents."""
import json,re,sys
from pathlib import Path
from core.renewal_envelope import read_envelope
from core.renewal_layout import GROUPS,ROLES,heat_for_round,fingerprint,model_count,CULTIVATION_START
from core.renewal_cultivation import cultivation_sources as fixed_sources
from public_identifiers import theory_label
from parent_rule_display import cultivation_sources
from build_lab_dashboard import theory_numbers

ROOT=Path(__file__).resolve().parents[2]
STORE=ROOT/"data/history_cache/continuous_lab"

def read(p):
    return json.loads(p.read_text(encoding="utf-8"))

def validate_candidate_matrix(n,meta,candidates):
    expected=model_count(n)*12
    ids=[c["id"] for c in candidates]
    if len(meta)!=expected or len(ids)!=expected or set(meta)!=set(ids):
        raise ValueError("incomplete or duplicate candidate lineage")
    if {number for number,_ in meta.values()}!=set(range(1,expected+1)):
        raise ValueError("invalid candidate numbering matrix")


def enrich(data,store=STORE):
    comparison=data.get("comparison") or {}
    candidates=comparison.get("candidates") or []
    if not candidates:return
    history=data["history"]
    n=history[-1]["round"]
    public=read(store/"rounds"/str(n)/"plan.json")
    if public.get("ruleMode")!="shared-v2":return
    plan=read_envelope(store/"renewal_sessions"/str(n)/"plan.json.gz")
    if plan["round"]!=n or plan["identity"]!=public["planIdentity"] or plan["identity"]!=fingerprint({k:v for k,v in plan.items() if k!="identity"}):
        raise ValueError("completed candidate plan mismatch")
    layout=plan["layout"]
    if layout["heat"]!=heat_for_round(n,len(plan['parents']['score'])==1):raise ValueError("candidate heat mismatch")
    parents={m["parentId"] for m in layout["models"] if m["parentId"]}
    labels={}
    for path in sorted((store/"rounds").glob("*/plan.json"),key=lambda p:int(p.parent.name)):
        r=int(path.parent.name)
        if r>=n:break
        for key,label in theory_numbers(r,read(path)).items():
            if key in parents:labels.setdefault(key,theory_label(label))
        if set(labels)==parents:break
    ranked="rankedRuleIds" in plan
    if ranked:
        previous=read_envelope(store/"renewal_sessions"/str(n-1)/"boundary.json.gz")
        if n>=CULTIVATION_START:
            sources={role:row["id"] if row else None for role,row in fixed_sources(n,previous["parents"],previous).items()}
        else:
            sources=[row["id"] for row in cultivation_sources(previous)]
    meta={}
    for m in layout["models"]:
        role,group=m["role"],m["group"]
        pid=m["parentId"]
        if group=="explore":
            if pid is not None:raise ValueError("exploration has direct parent")
        elif ranked and group=="cultivate":
            if n>=CULTIVATION_START:
                if role not in sources or pid!=sources[role]:raise ValueError("wrong fixed cultivation source")
            elif not role.isdigit() or not 1<=int(role)<=len(sources) or pid!=sources[int(role)-1]:
                raise ValueError("wrong cultivation source")
        elif pid!=plan["parents"][role][m["parentSlot"]]["id"]:
            raise ValueError("wrong generation parent")
        label=labels.get(pid) if pid else None
        if pid and not label:raise ValueError("parent theory number unavailable")
        for row in m["theories"]:
            if row["id"] in meta:raise ValueError("duplicate candidate")
            fields=dict(parentTheoryNumber=label,modelGroup=group,modelRole=None if ranked and group=="explore" else role,
                ruleGroup=row["ruleGroup"],ruleRole=row["ruleRole"] if ranked or row["ruleGroup"]!="explore" else None)
            if ranked:
                fields["ruleLabel"]={"maintain":"継承","improve":"進化","explore":"探索"}[row["ruleGroup"]]+row["ruleRole"]
            meta[row["id"]]=(row["number"],fields)
    validate_candidate_matrix(n,meta,candidates)
    for c in candidates:
        number,fields=meta[c["id"]]
        if c["theoryNumber"]!=f"R{n}-{number:02d}" or c["category"]!=fields["modelGroup"]:
            raise ValueError("candidate numbering/category mismatch")
        c.update(fields)
    if comparison.get("champion"):
        winner=next(c for c in candidates if c["id"]==comparison["champion"]["id"])
        comparison["champion"].update(meta[winner["id"]][1])
    print("PASS",len(meta),"candidate lineages",n,"direct parents",len(parents))

if __name__=="__main__":
    path=Path(sys.argv[1]);data=read(path);enrich(data)
    path.write_text(json.dumps(data,ensure_ascii=False,separators=(",",":")),encoding="utf-8")

