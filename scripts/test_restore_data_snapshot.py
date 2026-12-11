"""Verify snapshot recovery against two actual Git revisions."""
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib
import json
import subprocess

from restore_data_snapshot import export_snapshot


def git(root, *args):
    return subprocess.check_output(["git", *args], cwd=root, stderr=subprocess.STDOUT).decode().strip()


with TemporaryDirectory() as tmp:
    base = Path(tmp)
    repo = base/"repo"
    repo.mkdir()
    git(repo, "init")
    git(repo, "config", "user.name", "Snapshot Test")
    git(repo, "config", "user.email", "snapshot@example.invalid")
    (repo/"data/history_cache").mkdir(parents=True)
    race = repo/"data/races.json"
    state = repo/"data/history_cache/state.json"
    race.write_text('{"days":[]}', encoding="utf-8")
    state.write_text('{"round":1}', encoding="utf-8")
    (repo/"private.txt").write_text("not data")
    git(repo, "add", ".")
    git(repo, "commit", "-m", "first")
    first = git(repo, "rev-parse", "HEAD")
    state.write_text('{"round":2}', encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-m", "second")
    second = git(repo, "rev-parse", "HEAD")
    before = git(repo, "status", "--porcelain")
    for revision, number in ((first,1),(second,2)):
        target = base/f"snapshot-{number}"
        result = export_snapshot(repo, revision, target)
        manifest = json.loads((target/"snapshot-manifest.json").read_text())
        assert result["files"] == 2 and manifest["commit"] == revision
        assert json.loads((target/"data/history_cache/state.json").read_text())["round"] == number
        assert not (target/"private.txt").exists()
        for name, info in manifest["files"].items():
            assert hashlib.sha256((target/name).read_bytes()).hexdigest() == info["sha256"]
        try:
            export_snapshot(repo, revision, target)
        except ValueError:
            pass
        else:
            raise AssertionError("Overwrite accepted")
    assert json.loads(state.read_text())["round"] == 2 and git(repo,"status","--porcelain") == before
    try:
        export_snapshot(repo, first, repo/"inside")
    except ValueError:
        pass
    else:
        raise AssertionError("Restore into working tree accepted")
print("PASS committed data snapshot recovery, blob integrity, and no-overwrite guard")
