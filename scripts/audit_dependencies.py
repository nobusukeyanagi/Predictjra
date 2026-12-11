"""Static maintenance inventory; no data changes and no automatic deletion."""
import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"

def module_names(path):
    rel = path.relative_to(ROOT).with_suffix("")
    parts = rel.parts[:-1] if rel.name == "__init__" else rel.parts
    full = ".".join(parts)
    if not full:
        return set()
    names = {full}
    if parts[0] == "scripts" and len(parts)>1:
        names.add(".".join(parts[1:]))
    return names

def main():
    python = sorted(set(SCRIPTS.rglob("*.py")) | set(ROOT.glob("*.py")))
    names = {name:p for p in python for name in module_names(p)}
    imported = set()
    edges = 0
    for p in python:
        tree = ast.parse(p.read_text(encoding="utf-8"),filename=str(p))
        for node in ast.walk(tree):
            candidates = []
            if isinstance(node,ast.Import):
                candidates = [alias.name for alias in node.names]
            elif isinstance(node,ast.ImportFrom) and node.module:
                candidates = [node.module,*[node.module+"."+a.name for a in node.names]]
            for name in candidates:
                if name in names:
                    imported.add(names[name]);edges+=1
    workflow_refs = set()
    workflows = list((ROOT/".github/workflows").glob("*.yml"))
    for p in workflows:
        for name in re.findall(r"scripts/[\w./-]+\.(?:py|sh|cjs)",p.read_text(encoding="utf-8")):
            target=ROOT/name
            assert target.is_file(), (p.name,name)
            workflow_refs.add(target)
    assets=set()
    for p in ROOT.glob("*.html"):
        for name in re.findall(r'(?:src|href)="\./([^"?]+?\.(?:js|css))(?:\?[^"]*)?"',p.read_text(encoding="utf-8")):
            target=ROOT/name
            assert target.is_file(), (p.name,name)
            assets.add(target)
    candidates=[str(p.relative_to(ROOT)) for p in python if p not in imported|workflow_refs and not p.name.startswith(("test_","__init__"))]
    print(f"DEPENDENCY AUDIT: {len(python)} Python files, {edges} local import references, {len(workflows)} workflows, {len(workflow_refs)} workflow script references, {len(assets)} HTML asset references")
    print("Manual/indirect entrypoints retained (not proof of dead code):",", ".join(candidates))

if __name__=="__main__":
    main()
