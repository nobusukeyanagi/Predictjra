#!/usr/bin/env python3
"""Optional exact pinned virtual environment cache; no research data."""
import hashlib,json,os,platform,re,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
REQ=ROOT/"requirements.txt"
def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
def pins(p):
    result={}
    for raw in p.read_text().splitlines():
        line=raw.split("#",1)[0].strip()
        if not line:continue
        m=re.fullmatch(r"([A-Za-z0-9_.-]+)==([^\s#]+)",line)
        if not m:raise ValueError("unpinned dependency")
        name=m[1].lower().replace("_","-").replace(".","-")
        if name in result:raise ValueError("duplicate dependency")
        result[name]=m[2]
    if not result:raise ValueError("empty requirements")
    return result
def key():
    data={"requirements":digest(REQ),"verifier":digest(Path(__file__)),
          "python":sys.version,"binary":digest(Path(sys.executable).resolve()),
          "base":str(Path(sys.executable).resolve()),"machine":platform.machine(),
          "platform":platform.platform(),"libc":platform.libc_ver(),
          "runner":{k:os.environ.get(k,"") for k in ("ImageOS","ImageVersion","RUNNER_OS","RUNNER_ARCH","RUNNER_TEMP")}}
    return "renewal-python-env-v1-"+hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()
PROBE="""
import importlib.metadata as m,json,os,sys
import numpy,scipy,sklearn,pandas,joblib,threadpoolctl,bs4,lxml.etree,requests,selenium
print(json.dumps({"version":sys.version,"base":os.path.realpath(sys._base_executable),"prefix":os.path.realpath(sys.prefix),"packages":{d.metadata["Name"].lower().replace("_","-").replace(".","-"):d.version for d in m.distributions()}}))
"""
def verify(v):
    exe=v/"bin/python"
    if not exe.is_file():return False
    try:
        data=json.loads(subprocess.check_output([str(exe),"-I","-c",PROBE],text=True,timeout=60))
        if (data["version"]!=sys.version or data["base"]!=str(Path(sys.executable).resolve())
            or data["prefix"]!=str(v.resolve()) or any(data["packages"].get(k)!=value for k,value in pins(REQ).items())):
            return False
        subprocess.run([str(exe),"-I","-m","pip","check"],check=True,timeout=60)
    except (OSError,ValueError,KeyError,subprocess.SubprocessError) as e:
        print("PYTHON ENV invalid:",type(e).__name__,flush=True)
        return False
    print("PYTHON ENV verified exact pinned dependencies",flush=True)
    return True
def self_test():
    from tempfile import TemporaryDirectory
    from unittest.mock import patch
    with TemporaryDirectory() as d:
        p=Path(d)/"req";p.write_text("# comment\nNumPy==1.2.3\nfoo_bar==2.0\n")
        assert pins(p)=={"numpy":"1.2.3","foo-bar":"2.0"}
        p.write_text("numpy>=1\n")
        try:pins(p)
        except ValueError:pass
        else:raise AssertionError("unpinned accepted")
        p.write_text("numpy==1.2.3\n")
        v=Path(d)/"venv";(v/"bin").mkdir(parents=True);(v/"bin/python").touch()
        row={"version":sys.version,"base":str(Path(sys.executable).resolve()),"prefix":str(v.resolve()),"packages":{"numpy":"1.2.3"}}
        with patch.object(sys.modules[__name__],"REQ",p),patch.object(subprocess,"check_output",return_value=json.dumps(row)),patch.object(subprocess,"run"):
            assert verify(v)
        row["packages"]["numpy"]="0"
        with patch.object(sys.modules[__name__],"REQ",p),patch.object(subprocess,"check_output",return_value=json.dumps(row)):
            assert not verify(v)
        assert not verify(Path(d)/"missing")
    print("PASS exact dependency environment validation")
if __name__=="__main__":
    mode=sys.argv[1]
    if mode=="scope":
        with open(os.environ["GITHUB_OUTPUT"],"a") as f:f.write("key="+key()+"\n")
    elif mode=="verify":sys.exit(0 if verify(Path(sys.argv[2])) else 1)
    elif mode=="self-test":self_test()
    else:raise ValueError("unknown mode")
