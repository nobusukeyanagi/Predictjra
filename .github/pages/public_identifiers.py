"""Canonical public identifier vocabulary; never modify research identities.
All public round, theory and rule labels use R. Accept legacy L theory labels
on input only. Rule labels are emitted from the ordered shared bank.
"""
import json,re,sys
from pathlib import Path
LEGACY=re.compile(r"R(\d+)-(\d+)")
LOGIC=re.compile(r"L(\d+)-(\d+)")

def theory_label(value):
    if not isinstance(value,str):return value
    if value in ("R0","L0"):return "R0"
    m=LEGACY.fullmatch(value) or LOGIC.fullmatch(value)
    return f"R{int(m[1])}-{int(m[2]):02d}" if m else value

def normalize(value):
    changed=False
    if isinstance(value,dict):
        for k,v in value.items():
            if k in ("theoryNumber","parentTheoryNumber"):
                new=theory_label(v)
                if new!=v:value[k]=new;changed=True
            elif isinstance(v,(dict,list)):
                changed=normalize(v) or changed
    elif isinstance(value,list):
        for v in value:
            if isinstance(v,(dict,list)):changed=normalize(v) or changed
    return changed

def process(path):
    data=json.loads(path.read_text(encoding="utf-8"))
    if normalize(data):
        path.write_text(json.dumps(data,ensure_ascii=False,separators=(",",":")),encoding="utf-8")
    return data

def verify_dashboard(data):
    def walk(v):
        if isinstance(v,dict):
            for k,x in v.items():
                if k in ("theoryNumber","parentTheoryNumber") and isinstance(x,str):
                    assert not (x=="L0" or LOGIC.fullmatch(x)),x
                elif isinstance(x,(list,dict)):walk(x)
        elif isinstance(v,list):
            for x in v:walk(x)
    walk(data)
    for h in data.get("history",[]):
        assert re.fullmatch(r"R"+str(h["round"])+r"-\d{2,}",h["champion"]["theoryNumber"])
    for roles in (data.get("renewal") or {}).get("parentRules",{}).values():
        for e in roles.values():
            assert e["label"]=="―" or re.fullmatch(r"R"+str(e["sourceRound"])+r"-(0[1-9]|1[0-2])",e["label"])
    print("PASS unified public R round / theory / rule vocabulary")

def main():
    mode=sys.argv[1];root=Path(sys.argv[2])
    sample={"theoryNumber":"L267-01","round":267,"nested":[{"theoryNumber":"L0","label":"R267-01","id":"same"}]}
    assert normalize(sample) and sample=={"theoryNumber":"R267-01","round":267,"nested":[{"theoryNumber":"R0","label":"R267-01","id":"same"}]}
    assert not normalize(sample)
    if mode=="races":
        # Before list/shard generation: content-addressed filenames are then
        # calculated from the new labels, not patched after the fact.
        for p in [root/"data/races.json",*(root/"data/history_years").glob("????-??.json")]:process(p)
    elif mode=="dashboard":verify_dashboard(process(root/"data/logic-lab.json"))
    else:raise ValueError(mode)
if __name__=="__main__":main()
