from datetime import datetime,timezone,timedelta
from workflow_health import inspect,WORKFLOWS
at=datetime(2026,12,11,5,tzinfo=timezone.utc)
def run(n,conclusion="success",age=10,status="completed"):
    t=(at-timedelta(minutes=age)).isoformat()
    return {"id":n,"created_at":t,"updated_at":t,"status":status,"conclusion":conclusion}
assert len(WORKFLOWS)==6
assert not inspect("pages.yml",[run(1)],at)["alerts"]
assert inspect("pages.yml",[run(2,"failure"),run(1,age=15)],at)["recovery"]
assert not inspect("pages.yml",[run(3,None,1,"queued"),run(2,"failure")],at)["recovery"]
assert not inspect("pages.yml",[run(3,"failure",10),run(2,"failure",20),run(1,"failure",30)],at)["recovery"]
assert not inspect("pages.yml",[run(2,"failure",2)],at)["recovery"]
assert not inspect("pages.yml",[run(2,"cancelled",1),run(1)],at)["alerts"]
assert any(a["kind"]=="stall" for a in inspect("renewal-operational.yml",[run(1,None,180,"in_progress")],at)["alerts"])
assert any(a["kind"]=="stale" for a in inspect("renewal-operational.yml",[run(1,age=780)],at)["alerts"])
assert not inspect("production-replay.yml",[run(1,age=600)],at)["alerts"]
assert not inspect("pages.yml",[run(1,age=24*60)],at)["alerts"]
assert not inspect("update-races.yml",[run(1,age=11*60)],at)["alerts"]
assert any(a["kind"]=="stale" for a in inspect("update-races.yml",[run(1,age=13*60)],at)["alerts"])
assert not inspect("raw-racing.yml",[run(2,None,0,"in_progress"),run(1)],at,2)["alerts"]
print("PASS workflow health, cancelled-run handling, bounded publication recovery and stall detection")

assert not inspect("raw-racing.yml",[run(1,age=7*24*60)],at)["alerts"]
assert any(a["kind"]=="stale" for a in inspect("raw-racing.yml",[run(1,age=9*24*60)],at)["alerts"])
