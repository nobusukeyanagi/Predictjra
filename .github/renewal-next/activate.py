"""Apply staged allocation changes at a verified unfrozen boundary."""
import json
from pathlib import Path
root=Path.cwd()
folder=root/".github/renewal-next"
n=json.loads((root/"data/history_cache/continuous_lab/state.json").read_text())["round"]
if n<290:raise ValueError("Allocation cannot precede L290")
changes={}
for name in ("backend.json","ui.json","extra.json"):
    patch=json.loads((folder/name).read_text())
    for op in patch["ops"]:
        path=op["path"]
        text=changes.get(path)
        if text is None:text=(root/path).read_text(encoding="utf-8")
        if op["old"] not in text:raise ValueError("Staged change no longer matches "+path+" "+op["old"][:80])
        changes[path]=text.replace(op["old"],op["value"])
    for path,text in patch["newFiles"].items():
        if (root/path).exists():raise ValueError("Staged new file already exists "+path)
        changes[path]=text
config="scripts/research_maintenance.json"
cfg=json.loads((root/config).read_text())
if cfg.get("renewalAllocationStartRound") is not None:raise ValueError("Already activated")
cfg["renewalAllocationStartRound"]=n
changes[config]=json.dumps(cfg,indent=2)+"\n"
for path,text in changes.items():
    if path.endswith(".py"):compile(text,path,"exec")
for path,text in changes.items():
    (root/path).parent.mkdir(parents=True,exist_ok=True)
    (root/path).write_text(text,encoding="utf-8")
print("Validated staged source replacements for L"+str(n),flush=True)
