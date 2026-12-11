from copy import deepcopy
from audit_race_integrity import check_race
r={"raceId":"202606050209","raceNo":9,"horseCount":5,"horseNames":{str(n):str(n) for n in range(1,6)},"status":"hit","result":{"places":[[1,2],[3]],"winPayouts":[{"horses":[1],"payout":200},{"horses":[2],"payout":300}],"trifectas":[{"horses":[1,2,3],"payout":1200},{"horses":[2,1,3],"payout":1500}]}}
day="2026-12-06"
assert not check_race(r,day)
b=deepcopy(r);b["result"]["trifectas"][0]["horses"]=[3,2,1]
assert "trifecta_finish_mismatch" in check_race(b,day)
b=deepcopy(r);b["result"]["winPayouts"][0]["horses"]=[4]
assert {"win_not_winner","win_payout_coverage"}<=check_race(b,day)
b=deepcopy(r);b["result"]["trifectas"][0]["payout"]=-1
assert "trifectas_amount" in check_race(b,day)
b=deepcopy(r);b["result"]["places"]=[[1],[2],[3,4]];b["result"]["winPayouts"]=b["result"]["winPayouts"][:1];b["result"]["trifectas"]=[{"horses":[1,2,3],"payout":1000},{"horses":[1,2,4],"payout":2000}]
assert not check_race(b,day)
assert "race_identity" in check_race(r,"2025-12-06")
print("PASS race integrity, payout combinations, and dead heat boundary")
