#!/usr/bin/env python3
"""Export a verified committed data/ snapshot without changing the working tree."""
import argparse
import hashlib
import json
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]


def git(root, *args):
    return subprocess.check_output(["git", *args], cwd=root)


def export_snapshot(root, revision, destination):
    root = root.resolve()
    destination = destination.resolve()
    if destination.exists() or destination == root or root in destination.parents:
        raise ValueError("Destination must be a new directory outside the repository")
    commit = git(root, "rev-parse", "--verify", revision + "^{commit}").decode().strip()
    algorithm = git(root, "rev-parse", "--show-object-format").decode().strip()
    expected = {}
    for line in git(root, "ls-tree", "-r", "-z", commit, "--", "data/").split(b"\0"):
        if not line:
            continue
        meta, raw_name = line.split(b"\t", 1)
        mode, kind, oid = meta.decode().split()
        name = raw_name.decode("utf-8")
        parts = PurePosixPath(name).parts
        if kind != "blob" or mode not in ("100644", "100755") or not parts or parts[0] != "data" or ".." in parts:
            raise ValueError("Unsupported snapshot entry: " + name)
        expected[name] = oid
    if not expected or "data/races.json" not in expected:
        raise ValueError("Missing committed race data")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent, prefix=".predictjra-restore-") as temp:
        stage = Path(temp) / "snapshot"
        stage.mkdir()
        seen = {}
        proc = subprocess.Popen(["git", "archive", "--format=tar", commit, "data/"], cwd=root, stdout=subprocess.PIPE)
        try:
            with tarfile.open(fileobj=proc.stdout, mode="r|") as archive:
                for member in archive:
                    if member.isdir():
                        continue
                    name = member.name
                    if not member.isfile() or name not in expected or name in seen:
                        raise ValueError("Unexpected archive entry: " + name)
                    dest = stage / name
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    blob = hashlib.new(algorithm)
                    blob.update(f"blob {member.size}\0".encode())
                    digest = hashlib.sha256()
                    count = 0
                    with archive.extractfile(member) as source, dest.open("xb") as out:
                        while chunk := source.read(1024 * 1024):
                            out.write(chunk)
                            blob.update(chunk)
                            digest.update(chunk)
                            count += len(chunk)
                    if count != member.size or blob.hexdigest() != expected[name]:
                        raise ValueError("Snapshot content mismatch: " + name)
                    seen[name] = {"gitBlob": expected[name], "sha256": digest.hexdigest(), "bytes": count}
            if proc.wait():
                raise RuntimeError("git archive failed")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            proc.stdout.close()
        if set(seen) != set(expected):
            raise ValueError("Snapshot file coverage mismatch")
        manifest = {"version": 1, "commit": commit, "files": seen}
        (stage/"snapshot-manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2)+"\n", encoding="utf-8")
        if destination.exists():
            raise ValueError("Destination already exists")
        stage.rename(destination)
    return {"commit": commit, "files": len(seen), "bytes": sum(v["bytes"] for v in seen.values())}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("revision")
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    print(json.dumps(export_snapshot(ROOT, args.revision, args.destination), ensure_ascii=False))
