"""Tracked-source inventory, including relative imports and nested CI entrypoints.

Read-only. Classification is evidence of static reachability, not permission to
delete: dynamic imports, historical replay and externally invoked CLIs may
require a file even if no incoming edge was found.
"""
import ast
import json
import re
import subprocess
from collections import defaultdict, deque
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[2]
SUFFIXES = {".py", ".js", ".cjs", ".css", ".html", ".sh", ".yml", ".yaml"}
PREFIXES = ("scripts/", "assets/", ".github/pages/", ".github/workflows/", ".github/renewal-speedup/")
PATH_REF = re.compile(r"(?<![\w./-])(?:\./)?((?:scripts/|assets/|\.github/)[\w./-]+\.(?:py|js|cjs|css|html|sh|ya?ml))\b")
HTML_REF = re.compile(r'(?:src|href)="\./([^"?]+\.(?:js|css|html))(?:\?[^"]*)?"')


def tracked_sources():
    raw = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT)
    return sorted(
        p for p in raw.decode().split("\0")
        if p and PurePosixPath(p).suffix in SUFFIXES
        and ("/" not in p or p.startswith(PREFIXES))
    )


def aliases(path):
    p = PurePosixPath(path)
    parts = list(p.with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    if not parts:
        return set()
    if parts[:2] == [".github", "pages"]:
        return {".".join(parts[2:])}
    result = {".".join(parts)}
    if parts[0] == "scripts" and len(parts) > 1:
        result.add(".".join(parts[1:]))
    return result


def import_targets(node, package):
    if isinstance(node, ast.Import):
        return [a.name for a in node.names]
    if not isinstance(node, ast.ImportFrom):
        return []
    if node.level:
        if node.level > len(package):
            return []
        base = package[:len(package) - node.level + 1]
        module = ".".join([*base, *([node.module] if node.module else [])])
    else:
        module = node.module or ""
    return ([module] if module else []) + [
        ".".join(filter(None, (module, a.name))) for a in node.names if a.name != "*"
    ]


def test_file(path):
    return PurePosixPath(path).name.startswith("test_")


def graph_for(sources):
    names = defaultdict(set)
    graph = {p: set() for p in sources}
    for p in sources:
        if p.endswith(".py"):
            for name in aliases(p):
                names[name].add(p)
    roots = set(sources)
    for path, source in sources.items():
        edges = graph[path]
        edges.update(set(PATH_REF.findall(source)) & roots)
        if path.endswith(".html"):
            edges.update(set(HTML_REF.findall(source)) & roots)
        if path.endswith(".py"):
            p = PurePosixPath(path)
            package = list(p.parent.parts)
            if package[:2] == [".github", "pages"]:
                package = package[2:]
            for node in ast.walk(ast.parse(source, filename=path)):
                for name in import_targets(node, package):
                    matches = names.get(name, set())
                    # Sibling imports are preferred; other aliases are retained
                    # conservatively when the invocation context is ambiguous.
                    siblings = {m for m in matches if PurePosixPath(m).parent == p.parent}
                    edges.update(siblings or matches)
        edges.discard(path)
    return graph


def reachable(graph, roots, skip_tests=False):
    seen = set()
    pending = deque(roots)
    while pending:
        p = pending.popleft()
        if p in seen or (skip_tests and test_file(p)):
            continue
        seen.add(p)
        pending.extend(graph.get(p, ()))
    return seen


def classify(graph):
    active = {
        p for p in graph if p.startswith(".github/workflows/")
        and not p.endswith("/maintenance.yml")
    } | {"index.html", "logic-lab.html"}
    maintenance = {p for p in graph if p.endswith("/maintenance.yml")}
    tests = {p for p in graph if test_file(p)}
    production = reachable(graph, active, skip_tests=True)
    support = reachable(graph, maintenance | tests)
    incoming = {target for edges in graph.values() for target in edges}
    categories = defaultdict(list)
    for p in sorted(graph):
        if test_file(p):
            key = "verification"
        elif p in production:
            key = "production_or_publication"
        elif p in support:
            key = "maintenance_or_test_dependency"
        elif p in incoming:
            key = "indirect_or_legacy_dependency"
        else:
            key = "manual_dynamic_or_unreferenced_review"
        categories[key].append(p)
    return dict(categories)


def self_test():
    src = {
        "scripts/core/a.py": "from .b import f",
        "scripts/core/b.py": "from . import c",
        "scripts/core/c.py": "def f(): pass",
        "scripts/test_demo.py": "from core.a import f",
        ".github/workflows/pages.yml": "run: bash .github/pages/build.sh",
        ".github/pages/build.sh": "python3 scripts/core/a.py",
        "index.html": '<script src="./app.js"></script>',
        "app.js": "",
    }
    g = graph_for(src)
    assert g["scripts/core/a.py"] == {"scripts/core/b.py"}
    assert g["scripts/core/b.py"] == {"scripts/core/c.py"}
    assert "scripts/core/a.py" in g["scripts/test_demo.py"]
    assert "scripts/core/c.py" in reachable(g, {".github/workflows/pages.yml"})
    assert classify(g)["verification"] == ["scripts/test_demo.py"]


def main():
    self_test()
    sources = {p: (ROOT / p).read_text(encoding="utf-8") for p in tracked_sources()}
    graph = graph_for(sources)
    categories = classify(graph)
    print("TRACKED SOURCE INVENTORY", len(graph), "files;", sum(map(len, graph.values())), "static edges")
    for key, paths in sorted(categories.items()):
        print(key, len(paths))
        if key in ("manual_dynamic_or_unreferenced_review", "indirect_or_legacy_dependency"):
            for path in paths:
                print("  ", path)
    # Record the complete file-by-file inventory in the CI log, not the public site.
    print("SOURCE INVENTORY JSON", json.dumps(categories, ensure_ascii=False, sort_keys=True))
    print("PASS source inventory and relative-import/nested-workflow fixtures")


if __name__ == "__main__":
    main()
