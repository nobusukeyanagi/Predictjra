"""Public-only lineage from the immutable completed session, not current parents."""
import json,re,sys
from pathlib import Path
from core.renewal_envelope import read_envelope
from core.renewal_layout import GROUPS,ROLES,heat_for_round,fingerprint
from public_identifiers import theory_label
from build_lab_dashboard import theory_numbers

ROOT=Path(__file__).resolve().parents[2]
STORE=ROOT/"data/history_cache/continuous_lab"

def read(p):
    return json.loads(p.read_text(encoding="utf-8"))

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
    meta={}
    for m in layout["models"]:
        role,group=m["role"],m["group"]
        pid=m["parentId"]
        if group=="explore":
            if pid is not None:raise ValueError("exploration has direct parent")
        elif pid!=plan["parents"][role][m["parentSlot"]]["id"]:
            raise ValueError("wrong generation parent")
        label=labels.get(pid) if pid else None
        if pid and not label:raise ValueError("parent theory number unavailable")
        for row in m["theories"]:
            if row["id"] in meta:raise ValueError("duplicate candidate")
            meta[row["id"]]=(row["number"],dict(parentTheoryNumber=label,modelGroup=group,modelRole=role,
                ruleGroup=row["ruleGroup"],ruleRole=None if row["ruleGroup"]=="explore" else row["ruleRole"]))
    if len(meta)!=108 or set(meta)!={c["id"] for c in candidates}:raise ValueError("incomplete candidate lineage")
    for c in candidates:
        number,fields=meta[c["id"]]
        if c["theoryNumber"]!=f"L{n}-{number:02d}" or c["category"]!=fields["modelGroup"]:
            raise ValueError("candidate numbering/category mismatch")
        c.update(fields)
    if comparison.get("champion"):
        winner=next(c for c in candidates if c["id"]==comparison["champion"]["id"])
        comparison["champion"].update(meta[winner["id"]][1])
    print("PASS 108 candidate lineages",n,"direct parents",len(parents))

if __name__=="__main__":
    path=Path(sys.argv[1]);data=read(path);enrich(data)
    path.write_text(json.dumps(data,ensure_ascii=False,separators=(",",":")),encoding="utf-8")
