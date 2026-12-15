"""Restore a trusted adopted source revision for isolated live/replay inference.

Use the recorded Python/platform and numerical dependencies. Never modify
canonical race data or the adoption record.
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
import json,sys,contextlib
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
spec=request["spec"]
renewal=spec.get("family")=="renewal"
expanded=spec.get("family")=="expanded"
needs_raw=expanded or (renewal and spec["model"]["structure"]["family"]=="expanded")
read_day=None
with contextlib.redirect_stdout(sys.stderr):
    if needs_raw:
        from core.frozen_raw_days import reader
        read_day=reader(Path(request["dataRoot"]),request["rawCommit"])
    if request["mode"]=="replay":
        if renewal:
            from core.renewal_inference import replay
            picks=replay(spec["model"],spec["rule"],request["days"],read_day)
        elif expanded:
            from index_shadow import replay_projection
            picks=replay_projection(spec,request["days"],read_day)
        else:
            from production_replay import replay
            picks=replay(request["days"],{"spec":spec})
    else:
        day=request["day"]
        if renewal:
            from core.renewal_inference import live_scorer
            scorer=live_scorer(spec["model"],spec["rule"],request["priorDays"],day,read_day)
        elif expanded:
            from index_shadow import prepare_live_scorer
            prior={d["date"]:d["races"] for d in request["priorDays"]}
            scorer=prepare_live_scorer(spec,prior,day,read_day)
        else:
            model=gate.fitted_model(request["priorDays"],day,[spec["family"]])
            scorer=lambda race:gate.predict(model,day,race,spec)
        picks={}
        for race in request["races"]:
            if gate.lab().excluded(race):continue
            rid=race["raceId"]
            if rid in picks:raise ValueError("Duplicate target race")
            picks[rid]=scorer(race)
print(json.dumps(picks,allow_nan=False,separators=(",",":")))
"""


def _run(root,event,payload,*,python=None):
    """Restore source, verify ABI/dependencies and execute in a separate process.

    The saved thread settings are restored as part of the numerical contract.
    If the current interpreter lacks the exact numerical versions, a private
    venv is populated from the adopted requirements. A missing exact Python
    patch version or incompatible platform fails closed rather than guessing.
    """
    manifest=event["runtimeManifest"]
    expected=manifest["runtime"]
    python=str(python or os.environ.get("PREDICTJRA_FROZEN_PYTHON") or sys.executable)
    keys={"PATH","LD_LIBRARY_PATH","SYSTEMROOT","WINDIR","LANG","LC_ALL","SSL_CERT_FILE","SSL_CERT_DIR"}
    with TemporaryDirectory(prefix="predictjra-frozen-") as temp:
        destination=Path(temp)/"source"
        restore_source(root,manifest,destination)
        env={key:value for key,value in os.environ.items() if key in keys}
        env.update({k:v for k,v in expected["threads"].items() if v is not None})
        env["HOME"]=temp;env["TMPDIR"]=temp
        probe="import sys,json,platform,importlib.metadata as m; print(json.dumps({'python':sys.version.split()[0],'platform':{'system':platform.system(),'machine':platform.machine(),'libc':list(platform.libc_ver())},'packages':{d.metadata['Name'].lower().replace('_','-'):d.version for d in m.distributions()}}))"
        actual=json.loads(subprocess.check_output([python,"-I","-c",probe],text=True,env=env))
        if actual["python"]!=expected["python"] or actual["platform"]!=expected["platform"]:
            raise RuntimeError("Exact adopted Python/platform unavailable")
        if any(actual["packages"].get(k)!=v for k,v in expected["packages"].items()):
            venv=Path(temp)/"venv"
            subprocess.run([python,"-m","venv",str(venv)],env=env,check=True,timeout=120)
            python=str(venv/("Scripts/python.exe" if os.name=="nt" else "bin/python"))
            subprocess.run([python,"-m","pip","install","--disable-pip-version-check","-r",str(destination/"requirements.txt")],env=env,check=True,timeout=600)
        request={**payload,"manifest":manifest,"codeDigest":event["codeDigest"],"spec":event["spec"],"dataRoot":str(Path(root).resolve())}
        process=subprocess.run([python,"-I","-c",_WORKER],
            input=json.dumps(request,allow_nan=False),text=True,capture_output=True,
            cwd=destination,env=env,timeout=1500,check=True)
        return json.loads(process.stdout)


def predict(root,event,day,prior_days,races,*,python=None,raw_commit=None):
    if any(d["date"]>=day for d in prior_days):
        raise ValueError("Same-day or future training input")
    return _run(root,event,{"mode":"live","day":day,"priorDays":prior_days,"races":races,"rawCommit":raw_commit},python=python)


def replay(root,event,days,*,raw_commit=None,python=None):
    return _run(root,event,{"mode":"replay","days":days,"rawCommit":raw_commit},python=python)
