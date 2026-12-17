"""Enrich the public research dashboard, never the canonical research state.

The existing round audit deliberately sees the original stored R-number
vocabulary. Only after it passes do we normalize the public labels and verify
candidate lineage. Keep the individual adapters' CLI entry points for recovery.
"""
import json
import subprocess
import sys
from pathlib import Path

import candidate_lineage
import display_clock
import historical_best
import parent_rule_display
import public_identifiers

ROOT = Path(__file__).resolve().parents[2]


def write_dashboard(path, data):
    path.write_text(
        json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False),
        encoding="utf-8",
    )


def audit_original_numbers(path):
    subprocess.run(
        [sys.executable, str(ROOT / "scripts/test_public_rounds.py"), str(path.resolve())],
        cwd=ROOT,
        check=True,
    )


def finalize_dashboard(path, audit=audit_original_numbers):
    data = json.loads(path.read_text(encoding="utf-8"))
    display_clock.apply(data)
    parent_rule_display.enrich(data)
    parent_rule_display.annotate_pools(data)
    historical_best.apply(data)
    # The existing audit checks the persisted intermediate data against its
    # canonical report. It also executes all static public-round fixtures.
    write_dashboard(path, data)
    audit(path)
    public_identifiers.normalize(data)
    public_identifiers.verify_dashboard(data)
    candidate_lineage.enrich(data)
    write_dashboard(path, data)


if __name__ == "__main__":
    finalize_dashboard(Path(sys.argv[1]))
