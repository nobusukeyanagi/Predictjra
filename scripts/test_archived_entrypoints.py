"""Archived scripts retain their bytes and must not become active entrypoints."""
import ast
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / "docs/archived-rehearsals"
NAMES = {p.name for p in ARCHIVE.iterdir() if p.suffix in (".py", ".cjs")}
assert len(NAMES) >= 20
for name in NAMES:
    assert not (ROOT / "scripts" / name).exists(), name

# Check actual imports and path references, not documentary mentions or the
# separately retained core.renewal_rule_cutover compatibility module.
modules = {Path(n).stem for n in NAMES if n.endswith(".py")}
paths = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode().split("\0")
for name in paths:
    if not name or not (name.startswith(("scripts/", ".github/workflows/", ".github/pages/", ".github/renewal-speedup/", ".github/renewal-next/", "assets/")) or "/" not in name):
        continue
    if name == "scripts/test_archived_entrypoints.py":
        continue
    p = ROOT / name
    if p.suffix not in (".py", ".sh", ".yml", ".yaml", ".cjs", ".js", ".html"):
        continue
    source = p.read_text(encoding="utf-8")
    for retired in NAMES:
        assert not re.search(r"(?<![\w/.-])(?:\./)?scripts/" + re.escape(retired) + r"(?![\w.-])", source), (name, retired)
    if p.suffix == ".py":
        for node in ast.walk(ast.parse(source, filename=name)):
            if isinstance(node, ast.Import):
                targets = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and not node.level:
                targets = [node.module or ""]
                if node.module == "scripts":
                    targets += ["scripts." + alias.name for alias in node.names]
            else:
                continue
            for target in targets:
                assert target.removeprefix("scripts.") not in modules, (name, target)
print("PASS archived entrypoints separated:", len(NAMES), "files")
