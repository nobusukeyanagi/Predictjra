from pathlib import Path
from tempfile import TemporaryDirectory
from research_maintenance import paused, current_pause

with TemporaryDirectory() as tmp:
    root = Path(tmp)
    (root/"scripts").mkdir()
    config = root/"scripts/research_maintenance.json"
    assert not paused({"round":166},root)
    config.write_text('{"pauseAfterRound":165}')
    assert not paused({"round":164},root)
    assert not paused({"round":165},root)
    assert paused({"round":166},root)
    assert paused({"round":167},root)
    path = root/"data/history_cache/continuous_lab/state.json"
    path.parent.mkdir(parents=True)
    path.write_text('{"round":166}')
    assert current_pause(root)
    config.write_text('{"pauseAfterRound":null}')
    assert not current_pause(root)
print("PASS maintenance boundary preserves current round and stops its successor")
