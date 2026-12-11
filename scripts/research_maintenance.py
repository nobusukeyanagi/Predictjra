"""A deliberate maintenance hold at a completed research-round boundary."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def pause_after(root=ROOT):
    path = root / "scripts/research_maintenance.json"
    if not path.exists():
        return None
    value = json.loads(path.read_text(encoding="utf-8")).get("pauseAfterRound")
    if value is None:
        return None
    if type(value) is not int or value < 1:
        raise ValueError("Invalid maintenance boundary")
    return value


def paused(state, root=ROOT):
    limit = pause_after(root)
    return limit is not None and int(state["round"]) > limit


def current_pause(root=ROOT):
    path = root / "data/history_cache/continuous_lab/state.json"
    return path.exists() and paused(json.loads(path.read_text(encoding="utf-8")), root)
