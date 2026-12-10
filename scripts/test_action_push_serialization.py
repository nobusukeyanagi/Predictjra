#!/usr/bin/env python3
"""Regression contract for Actions that write Predictjra main.

Live updates and manual historical validation share one workflow-level
concurrency group. Both jobs must safely retry non-conflicting pushes without
force-pushing; historical validation cannot promote legacy prediction code.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UPDATE = ROOT / ".github" / "workflows" / "update-races.yml"
GROUP = "group: predictjra-data-writer"


def check(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    assert GROUP in text, f"{path.name}: shared writer concurrency group is missing"
    assert "cancel-in-progress: false" in text, f"{path.name}: writer must queue, not cancel"
    assert "git push origin HEAD:main" in text, f"{path.name}: explicit safe push is missing"
    assert "git fetch origin main" in text, f"{path.name}: push retry fetch is missing"
    assert "git rebase origin/main" in text, f"{path.name}: push retry rebase is missing"
    assert "force" not in "\n".join(
        line.lower() for line in text.splitlines()
        if line.strip().startswith("git push")
    ), f"{path.name}: force-push must never be used"


def main() -> int:
    check(UPDATE)
    text = UPDATE.read_text(encoding="utf-8")
    assert "inputs.mode != 'rebuild'" in text
    assert "inputs.mode == 'rebuild'" in text
    assert text.count("git push origin HEAD:main") == 2
    assert text.count("git rebase origin/main") == 2
    assert "cp scripts/prediction_logic_candidate.py scripts/prediction_logic_production.py" not in text
    assert "git add -A -- data/history_cache/manifest.json" in text
    assert not (UPDATE.parent / "rebuild-history.yml").exists()
    assert not (UPDATE.parent / "raw-racing-research.yml").exists()
    print("OK: unified race-data writer, isolated rebuild validation and safe push contract passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
