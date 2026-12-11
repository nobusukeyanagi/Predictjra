"""Fail-closed runtime identity for new research rounds.

The code fingerprint covers actual tracked source bytes, not just the commit
label. An immutable round must not mix different Python or numerical runtimes.
This guard does not install or automatically restore an old environment.
"""
import hashlib
import json
import os
import platform
import subprocess
import sys
from importlib.metadata import version, PackageNotFoundError
from pathlib import Path

PACKAGES = ("numpy", "scipy", "scikit-learn", "pandas", "joblib", "threadpoolctl")
THREAD_ENV = ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "BLIS_NUM_THREADS")


def source_files(root):
    names = subprocess.check_output(["git", "ls-files", "-z"], cwd=root).decode().split("\0")
    return sorted(name for name in names if name and (
        name == "requirements.txt" or
        (name.endswith(".py") and (name.startswith("scripts/") or "/" not in name)
         and not Path(name).name.startswith("test_"))
    ))


def identity(root):
    files = {name: hashlib.sha256((root/name).read_bytes()).hexdigest() for name in source_files(root)}
    packages = {}
    for name in PACKAGES:
        try:
            packages[name] = version(name)
        except PackageNotFoundError:
            packages[name] = None
    return {
        "version": 1,
        "code": hashlib.sha256(json.dumps(files, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
        "python": sys.version.split()[0],
        "packages": packages,
        "platform": {"system": platform.system(), "machine": platform.machine(), "libc": list(platform.libc_ver())},
        "threads": {name: os.environ.get(name) for name in THREAD_ENV},
    }


def verify(expected, actual):
    if expected != actual:
        differences = sorted(key for key in set(expected) | set(actual) if expected.get(key) != actual.get(key))
        raise RuntimeError("Research runtime changed within frozen round: " + ", ".join(differences))


def verify_plan(plan, root):
    manifest = plan.get("researchManifest") or {}
    # Earlier rounds were completed before this contract was introduced.
    if manifest.get("version", 1) >= 2:
        if not manifest.get("runtime"):
            raise RuntimeError("Frozen research runtime missing")
        verify(manifest["runtime"], identity(root))
