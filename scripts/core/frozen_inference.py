"""Restore a trusted adopted source revision and run isolated selection inference.

This is a read-only verification path, not an automatic production fallback.
Use a Python executable with the recorded numerical dependency versions.
"""
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
import hashlib
import json
import os
import re
import subprocess
import sys

from core.research_runtime import THREAD_ENV


def restore_source(root, manifest, destination):
    commit = manifest.get("commit")
    if not re.fullmatch(r"[0-9a-f]{40}", str(commit)):
        raise ValueError("Invalid frozen source revision")
    if manifest.get("version") != 2 or not manifest.get("runtime"):
        raise ValueError("A complete version-2 runtime manifest is required")
    if destination.exists():
        raise ValueError("Frozen destination already exists")
    files = manifest["files"]
    if "requirements.txt" not in files or "scripts/promotion_gate.py" not in files:
        raise ValueError("Incomplete frozen source manifest")
    # Only trusted regular source files from the exact Git commit may be restored.
    entries = {}
    listing = subprocess.check_output(["git", "ls-tree", "-r", "-z", commit], cwd=root)
    for entry in listing.split(b"\0"):
        if not entry:
            continue
        meta, name = entry.split(b"\t", 1)
        mode, kind, oid = meta.decode().split()
        entries[name.decode()] = (mode, kind, oid)
    for name, digest in files.items():
        path = PurePosixPath(name)
        if path.is_absolute() or ".." in path.parts or str(path) != name:
            raise ValueError("Invalid frozen path: "+name)
        if name != "requirements.txt" and not (
            path.suffix == ".py" and (len(path.parts) == 1 or path.parts[0] == "scripts")
            and not path.name.startswith("test_")
        ):
            raise ValueError("Non-source file in frozen manifest: "+name)
        if entries.get(name, ("", "", ""))[:2] not in (("100644","blob"),("100755","blob")):
            raise ValueError("Missing regular committed source: "+name)
        if not re.fullmatch(r"[a-f0-9]{64}", str(digest)):
            raise ValueError("Invalid frozen file digest")
    destination.mkdir()
    for name, expected in files.items():
        payload = subprocess.check_output(["git", "show", commit+":"+name], cwd=root)
        if hashlib.sha256(payload).hexdigest() != expected:
            raise ValueError("Frozen source digest mismatch: "+name)
        path = destination/name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
    # The runtime contract computes identity over tracked source paths.
    subprocess.run(["git","init","-q",str(destination)],check=True)
    subprocess.run(["git","add","-f","--",*sorted(files)],cwd=destination,check=True)


_WORKER = r"""
import json,sys
from pathlib import Path
root=Path.cwd()
sys.path.insert(0,str(root))
sys.path.insert(0,str(root/"scripts"))
import promotion_gate as gate
from core.research_runtime import identity,verify
request=json.load(sys.stdin)
if Path(gate.__file__).resolve()!=root/"scripts/promotion_gate.py":
    raise RuntimeError("Unexpected inference module")
manifest=request["manifest"]
verify(manifest["runtime"],identity(root))
gate.verify_runtime_manifest(manifest)
if gate.digest()!=request["codeDigest"]:
    raise RuntimeError("Frozen prediction logic digest mismatch")
day=request["day"]
spec=request["spec"]
if spec.get("family")=="expanded":
    raise ValueError("Expanded index inference is not enabled here")
model=gate.fitted_model(request["priorDays"],day,[spec["family"]])
picks={}
for race in request["races"]:
    if gate.lab().excluded(race):
        continue
    rid=race["raceId"]
    if rid in picks:
        raise ValueError("Duplicate target race")
    picks[rid]=gate.predict(model,day,race,spec)
print(json.dumps(picks,allow_nan=False,separators=(",",":")))
"""


def predict(root, event, day, prior_days, races, *, python=None):
    """Verify the manifest before importing old code in a separate interpreter."""
    if any(d["date"] >= day for d in prior_days):
        raise ValueError("Same-day or future training input")
    if event.get("spec",{}).get("family")=="expanded":
        raise ValueError("Expanded index production inference is not enabled")
    manifest=event["runtimeManifest"]
    with TemporaryDirectory(prefix="predictjra-frozen-") as temp:
        destination=Path(temp)/"source"
        restore_source(root,manifest,destination)
        # Verify the restored interpreter and dependencies inside the process.
        # Do not pass GitHub credentials, PYTHONPATH, or unrelated environment.
        keys={"PATH","LD_LIBRARY_PATH","SYSTEMROOT","WINDIR","LANG","LC_ALL",*THREAD_ENV}
        env={key:value for key,value in os.environ.items() if key in keys}
        env["HOME"]=temp
        env["TMPDIR"]=temp
        payload={"manifest":manifest,"codeDigest":event["codeDigest"],"spec":event["spec"],
                 "day":day,"priorDays":prior_days,"races":races}
        process=subprocess.run([str(python or sys.executable),"-I","-c",_WORKER],
            input=json.dumps(payload,allow_nan=False),text=True,capture_output=True,
            cwd=destination,env=env,timeout=300,check=True)
        return json.loads(process.stdout)
