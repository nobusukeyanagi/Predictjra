"""Bounded operational health check using GitHub's own workflow run metadata.
No research data changes, and no restart of a failed research computation.
"""
import hashlib
import json
import os
import subprocess
from datetime import datetime,timezone
from pathlib import Path

# On-demand replay has no regular interval; only actual failures are relevant.
WORKFLOWS={
    "update-races.yml":("01 最新データ取得",18,150),
    "raw-racing.yml":("04 競走データ補完",3,120),
    "logic-lab.yml":("03 理論研究",8,100),
    "production-replay.yml":("04 予想再構築",None,100),
    "pages.yml":("05 ページ公開",None,60),
    "research-extension.yml":("06 研究期間拡張",4,180),
    "race-grade.yml":("07 競走格補完",3,30),
}
ACTIVE={"queued","in_progress","pending","waiting","requested"}
FAILED={"failure","timed_out","action_required","startup_failure"}
def dt(s):
    return datetime.fromisoformat(s.replace("Z","+00:00"))

def inspect(name,runs,at,current_id=None):
    label,stale_hours,max_minutes=WORKFLOWS[name]
    runs=[r for r in runs if str(r["id"])!=str(current_id)]
    runs.sort(key=lambda r:r["created_at"],reverse=True)
    active=[r for r in runs if r["status"] in ACTIVE]
    completed=[r for r in runs if r["status"]=="completed" and r.get("conclusion") in FAILED|{"success"}]
    successes=[r for r in completed if r["conclusion"]=="success"]
    streak=0
    for r in completed:
        if r["conclusion"] not in FAILED:break
        streak+=1
    alerts=[]
    latest=completed[0] if completed else None
    if latest and latest["conclusion"] in FAILED and (streak>=2 or not active):
        alerts.append({"workflow":name,"kind":"failure","run":latest["id"],"message":f"{label}：連続失敗 {streak}回"})
    for r in active:
        minutes=(at-dt(r["created_at"])).total_seconds()/60
        if minutes>max_minutes:
            alerts.append({"workflow":name,"kind":"stall","run":r["id"],"message":f"{label}：長時間実行・待機（{int(minutes)}分）"})
    if stale_hours and not active and (not successes or (at-dt(successes[0]["updated_at"])).total_seconds()>stale_hours*3600):
        alerts.append({"workflow":name,"kind":"stale","run":successes[0]["id"] if successes else None,"message":f"{label}：{stale_hours}時間以上正常終了なし"})
    durations=[max(0,(dt(r["updated_at"])-dt(r.get("run_started_at") or r["created_at"])).total_seconds()) for r in completed]
    # At most two consecutive failures are automatically retried, once per
    # monitor run. Repeated deterministic failures need human investigation.
    recovery=bool(name=="pages.yml" and latest and latest["conclusion"] in FAILED and 1<=streak<=2 and not active and (at-dt(latest["updated_at"])).total_seconds()>=300)
    return {"alerts":alerts,"recovery":recovery,"latestRun":latest["id"] if latest else None,"active":len(active),"sampleRuns":len(runs),"successes":len(successes),"failures":sum(r["conclusion"] in FAILED for r in completed),"meanSeconds":round(sum(durations)/len(durations),1) if durations else None}

def main():
    repo=os.environ["GITHUB_REPOSITORY"]
    at=datetime.now(timezone.utc)
    result={}
    for file in WORKFLOWS:
        try:
            raw=subprocess.check_output(["gh","api",f"repos/{repo}/actions/workflows/{file}/runs?per_page=20"],text=True,timeout=20)
            result[file]=inspect(file,json.loads(raw)["workflow_runs"],at,os.environ.get("GITHUB_RUN_ID"))
        except Exception as exc:
            result[file]={"alerts":[{"workflow":file,"kind":"monitor_error","run":None,"message":WORKFLOWS[file][0]+"：監視情報取得失敗"}],"recovery":False}
            print("::warning::Health query failed for "+file,flush=True)
    from research_maintenance import current_pause
    if current_pause():
        # Intentional maintenance is not a stale research incident. Keep
        # genuine failures and other workflow alerts visible.
        research=result["logic-lab.yml"]
        research["maintenancePaused"]=True
        research["alerts"]=[a for a in research["alerts"] if a["kind"]!="stale"]
    alerts=[a for r in result.values() for a in r["alerts"]]
    # Deduplicate by alert type and workflow per UTC day, not changing minute or run ID.
    key=hashlib.sha256(json.dumps(sorted((a["workflow"],a["kind"]) for a in alerts)).encode()).hexdigest()[:24]
    pages=result["pages.yml"]
    report={"checkedAt":at.isoformat(),"workflows":result,"alerts":alerts}
    out=Path(os.environ["RUNNER_TEMP"])/"predictjra-health.json"
    out.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print("WORKFLOW HEALTH",json.dumps(report,ensure_ascii=False),flush=True)
    for alert in alerts:print("::warning::"+alert["message"],flush=True)
    with open(os.environ["GITHUB_OUTPUT"],"a",encoding="utf-8") as f:
        f.write("alert="+str(bool(alerts)).lower()+"\n")
        f.write("alert_key="+at.date().isoformat()+"-"+key+"\n")
        f.write("recover="+str(pages["recovery"]).lower()+"\n")
        f.write("recovery_key="+str(pages.get("latestRun") or "none")+"\n")

if __name__=="__main__":
    main()
