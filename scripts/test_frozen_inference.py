"""Source restoration and isolated actual fitted selection parity."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import date,timedelta
import hashlib
import subprocess
import continuous_lab as lab
import promotion_gate as gate
from core.frozen_inference import restore_source,predict

# Prove restoration uses the frozen commit, never the changed working copy.
with TemporaryDirectory() as tmp:
    root=Path(tmp)/"repo";root.mkdir()
    def git(*args):
        return subprocess.check_output(["git",*args],cwd=root,text=True).strip()
    git("init","-q");git("config","user.name","Test");git("config","user.email","test@example.invalid")
    paths={"requirements.txt":b"numpy==1\n","scripts/promotion_gate.py":b"# frozen implementation\n"}
    for name,content in paths.items():
        path=root/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(content)
    git("add",".");git("commit","-qm","frozen")
    manifest={"version":2,"commit":git("rev-parse","HEAD"),"runtime":{"code":"fixture"},
              "files":{name:hashlib.sha256(data).hexdigest() for name,data in paths.items()}}
    (root/"scripts/promotion_gate.py").write_text("# changed working copy")
    dest=Path(tmp)/"restored"
    restore_source(root,manifest,dest)
    assert (dest/"scripts/promotion_gate.py").read_bytes()==paths["scripts/promotion_gate.py"]
    assert (root/"scripts/promotion_gate.py").read_text()=="# changed working copy"
    bad=deepcopy(manifest);bad["files"]["scripts/promotion_gate.py"]="0"*64
    try:restore_source(root,bad,Path(tmp)/"bad")
    except ValueError:pass
    else:raise AssertionError("Invalid source digest accepted")
print("PASS exact prior-commit source restoration and tamper rejection")

# Actual repository code and dependencies, fitted on synthetic earlier days.
# One target date; no production event or data written.
if __import__("os").environ.get("GITHUB_ACTIONS")=="true":
    fixture={"raceId":"202601010101","horseCount":5,
             "prediction":{"axes":[1,2],"opponents":[3],"excluded":[4]},"danger":[4],
             "status":"hit","result":{"places":[[1],[2],[3]],"winPayouts":[{"horses":[1],"payout":300}]},
             "modelMeta":{"indexDetail":{"horses":[{"no":i,"recent":["50/60/70"],"total":80-i,"rank":i,"expectedPopularity":i} for i in range(1,6)]}}}
    prior=[]
    for i in range(20):
        day=(date(2026,1,1)+timedelta(days=i)).isoformat()
        races=[]
        for j in range(12):
            race=deepcopy(fixture);race["raceId"]=f"{i}-{j}"
            winner=(i+j)%5+1
            others=[n for n in range(1,6) if n!=winner]
            race["result"]={"places":[[winner],[others[0]],[others[1]]],"winPayouts":[{"horses":[winner],"payout":300}]}
            races.append(race)
        prior.append({"date":day,"races":races})
    day="2026-01-21"
    target=deepcopy(fixture);target["raceId"]="target";target.pop("result")
    spec=lab.fixed_grid(0)[0]
    event={"spec":spec,"runtimeManifest":gate.runtime_manifest(),"codeDigest":gate.digest()}
    model=gate.fitted_model(prior,day,[spec["family"]])
    expected={target["raceId"]:gate.predict(model,day,target,spec)}
    assert predict(lab.ROOT,event,day,prior,[target])==expected
    print("PASS actual frozen code, exact numerical environment and isolated fitted prediction parity")


# Replay via restored source, rather than current working code.
if __import__("os").environ.get("GITHUB_ACTIONS")=="true":
    from core.frozen_inference import replay as restored_replay
    from production_replay import replay as current_replay
    assert restored_replay(lab.ROOT,event,prior)==current_replay(prior,event)
    print("PASS frozen full-period selection reconstruction")
