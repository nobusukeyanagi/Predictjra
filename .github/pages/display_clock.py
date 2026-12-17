"""Page-only display clock. Never part of the frozen research runtime."""
from datetime import datetime, timezone
from pathlib import Path
import base64, json, os, subprocess, sys
from urllib.request import Request, urlopen
from urllib.parse import urlencode
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"scripts"))
from build_lab_dashboard import renewal_started_at, RENEWAL_FIRST_ROUND

def display_clock_window(completed_at, initially_paused, changes):
    """Use the prior verified completion; subtract deliberate maintenance holds."""
    origin=datetime.fromisoformat(completed_at.replace("Z","+00:00"))
    stopped=origin if initially_paused else None
    for stamp,paused in sorted(changes,key=lambda x:datetime.fromisoformat(x[0].replace("Z","+00:00"))):
        at=datetime.fromisoformat(stamp.replace("Z","+00:00"))
        if at<origin and stopped is None:
            continue
        if paused and stopped is None:
            stopped=at
        elif not paused and stopped is not None:
            origin+=at-stopped
            stopped=None
    return {"displayStartedAt":origin.isoformat(),"displayStoppedAt":stopped.isoformat() if stopped else None}


def renewal_display_clock(number, completion, paused):
    if not completion:return {}
    at=completion["at"]
    token=os.environ.get("GH_TOKEN")
    repo=os.environ.get("GITHUB_REPOSITORY")
    path="scripts/research_maintenance.json"
    try:
        def api(endpoint,params):
            request=Request("https://api.github.com/repos/"+repo+"/"+endpoint+"?"+urlencode(params),
                            headers={"Authorization":"Bearer "+token,"Accept":"application/vnd.github+json"})
            with urlopen(request,timeout=8) as response:return json.load(response)
        def is_paused(ref):
            item=api("contents/"+path,{"ref":ref})
            cfg=json.loads(base64.b64decode(item["content"]))
            boundary=cfg.get("pauseAfterRound")
            return (boundary is not None and number>boundary) or cfg.get("renewalOperationalReady") is not True
        # Most rounds have no maintenance changes; reuse the current state then.
        changes=[]
        page=1
        while True:
            batch=api("commits",{"sha":completion["head"],"path":path,"since":at,"per_page":100,"page":page})
            changes.extend(c for c in batch if c["sha"]!=completion["sha"])
            if len(batch)<100:break
            page+=1
        if not changes:return display_clock_window(at,paused,[])
        initial=is_paused(completion["sha"])
        transitions=[(c["commit"]["committer"]["date"],is_paused(c["sha"])) for c in reversed(changes)]
        # A stale/incomplete history must not override the actual maintenance state.
        if transitions[-1][1]!=paused:raise ValueError("maintenance clock state mismatch")
        return display_clock_window(at,initial,transitions)
    except (OSError,ValueError,TypeError,KeyError,AttributeError) as exc:
        print("Display clock maintenance history unavailable:",type(exc).__name__)
        return display_clock_window(at,paused,[])



def apply(data):
    number=data["round"]
    token=os.environ.get("GH_TOKEN")
    repo=os.environ.get("GITHUB_REPOSITORY")
    if number<=RENEWAL_FIRST_ROUND or not token or not repo:return
    try:
        head=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip()
        query=urlencode({"sha":head,"path":"data/history_cache/continuous_lab/state.json","per_page":10})
        req=Request("https://api.github.com/repos/"+repo+"/commits?"+query,headers={"Authorization":"Bearer "+token,"Accept":"application/vnd.github+json"})
        with urlopen(req,timeout=8) as response:commits=json.load(response)
        matches=[c for c in commits if c.get("commit",{}).get("message","").split("\n",1)[0]==f"Renewal: complete research round {number-1}"]
        if len(matches)!=1 or not renewal_started_at(number-1):return
        item=matches[0]
        completion={"at":item["commit"]["committer"]["date"],"sha":item["sha"],"head":head}
        data["roundTiming"].update(renewal_display_clock(number,completion,data.get("maintenance",{}).get("paused",False)))
    except (OSError,ValueError,TypeError,KeyError,AttributeError,subprocess.SubprocessError) as exc:
        print("Display clock unavailable:",type(exc).__name__)

if __name__=="__main__":
    p=Path(sys.argv[1])
    data=json.loads(p.read_text())
    apply(data)
    p.write_text(json.dumps(data,ensure_ascii=False,separators=(",",":"),allow_nan=False)+"\n",encoding="utf-8")
