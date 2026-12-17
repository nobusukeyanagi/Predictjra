#!/usr/bin/env python3
"""Run Predictjra regression checks from one stable entry point.

This utility is for local/maintenance use.  It does not change production data or
prediction logic.  ``quick`` focuses on prediction/selection contracts; ``full`` runs
all self-contained ``scripts/test_*.py`` regression scripts.
"""
from __future__ import annotations

import argparse
import compileall
import hashlib
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"

QUICK_TESTS = [
    "test_project_layout.py",
    "test_prediction_logic.py",
    "test_prediction_logic_production.py",
    "test_predict_engine.py",
    "test_popularity_v54.py",
    "test_single_win_d2.py",
    "test_single_win_d3.py",
    "test_v67_single_roi_weights.py",
    "test_v68_d_single_ev.py",
    "test_current_ui.py",
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--profile",
        choices=("quick", "full", "changed"),
        default="quick",
        help="quick = prediction-focused checks, full = all regression scripts, changed = conservative commit-diff selection",
    )
    parser.add_argument("--changed-from", help="Base revision for changed profile (compares committed tree to HEAD)")
    parser.add_argument("--list", action="store_true", help="list tests without running them")
    parser.add_argument(
        "--continue-on-error",
        action="store_true",
        help="run remaining tests after a failure and report all failures at the end",
    )
    parser.add_argument(
        "--skip-compile",
        action="store_true",
        help="skip repository-wide Python compile check",
    )
    return parser.parse_args()


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def candidate_status() -> str:
    candidate = SCRIPTS / "prediction_logic_candidate.py"
    production = SCRIPTS / "prediction_logic_production.py"
    if not candidate.is_file() or not production.is_file():
        return "candidate/production status unavailable"
    return "candidate=production" if sha256(candidate) == sha256(production) else "candidate differs from production"


def selected_tests(profile: str) -> list[Path]:
    if profile == "quick":
        return [SCRIPTS / name for name in QUICK_TESTS]
    # Explicit historical replay requires a selected --round; real-artifact
    # rehearsals have their own maintenance mode. Neither is a no-argument test.
    manual = {"test_renewal_rule_compat.py"}
    return sorted(p for p in SCRIPTS.glob("test_*.py")
                  if not p.name.endswith("_real.py") and p.name not in manual) + [SCRIPTS / "test_prediction_frontend.cjs"]


def changed_tests(paths):
    """Reduce scope only for a narrow, explicitly safe set of changes."""
    ui = {"index.html", "logic-lab.html", "styles.css", "logic-lab.css"}
    docs = lambda p: p.startswith("docs/") and p.endswith(".md") or p == "README.md"
    relevant = {p for p in paths if not docs(p)}
    if not relevant:
        return []
    if relevant <= ui:
        return [SCRIPTS/"test_current_ui.py", SCRIPTS/"test_prediction_frontend.cjs"]
    # Python, JS, workflow, schema, data and unknown changes can cross boundaries.
    return selected_tests("full")


def main() -> int:
    args = parse_args()
    if args.profile == "changed":
        if not args.changed_from:
            print("--changed-from is required for changed profile", file=sys.stderr)
            return 2
        try:
            base = subprocess.check_output(["git","rev-parse","--verify",args.changed_from+"^{commit}"],cwd=ROOT,text=True).strip()
            changes = subprocess.check_output(["git","diff","--name-only","--no-renames","-z",base,"HEAD"],cwd=ROOT).decode().split("\0")
            tests = changed_tests([p for p in changes if p])
        except (subprocess.CalledProcessError, UnicodeError):
            print("Cannot verify diff; run full regression instead", file=sys.stderr)
            tests = selected_tests("full")
    else:
        tests = selected_tests(args.profile)

    missing = [str(path.relative_to(ROOT)) for path in tests if not path.is_file()]
    if missing:
        print("Missing regression test(s): " + ", ".join(missing), file=sys.stderr)
        return 2

    print(f"Predictjra regression profile: {args.profile}")
    print(f"Logic snapshots: {candidate_status()}")
    print(f"Tests selected: {len(tests)}")

    if args.list:
        for path in tests:
            print(path.relative_to(ROOT))
        return 0

    if not args.skip_compile:
        print("\n== compileall ==")
        if not (compileall.compile_dir(SCRIPTS, quiet=1) and all(compileall.compile_file(p, quiet=1) for p in ROOT.glob("*.py"))):
            print("Python compile check failed.", file=sys.stderr)
            return 1

    env = os.environ.copy()
    current = env.get("PYTHONPATH", "")
    prefix = os.pathsep.join((str(SCRIPTS), str(ROOT)))
    env["PYTHONPATH"] = prefix if not current else prefix + os.pathsep + current

    failures: list[str] = []
    for path in tests:
        rel = str(path.relative_to(ROOT))
        print(f"\n== {rel} ==")
        started = time.monotonic()
        command = ["node" if path.suffix == ".cjs" else sys.executable, str(path)]
        try:
            result = subprocess.run(command, cwd=ROOT, env=env, check=False, timeout=300)
            passed = result.returncode == 0
        except subprocess.TimeoutExpired:
            passed = False
            print("Test timed out", file=sys.stderr)
        print(f"TEST RESULT {rel}: {'PASS' if passed else 'FAIL'} ({time.monotonic() - started:.2f}s)", flush=True)
        if not passed:
            failures.append(rel)
            if not args.continue_on_error:
                break

    if failures:
        print("\nFAILED: " + ", ".join(failures), file=sys.stderr)
        return 1

    print(f"\nOK: {len(tests)} regression scripts passed ({args.profile})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
