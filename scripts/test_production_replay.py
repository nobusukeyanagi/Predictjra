"""Validate public projection without altering original results or predictions."""
from copy import deepcopy
from production_replay import apply_prediction,aggregate,baseline
r={"raceId":"202601010101","prediction":{"axes":[1,2],"opponents":[3],"excluded":[4]},
   "danger":[4],"modelMeta":{"indexDetail":{"horses":[{"no":n} for n in range(1,6)]}},
   "result":{"places":[[4],[2],[3]],"winPayouts":[{"horses":[4],"payout":500}],
             "trifectas":[{"horses":[4,2,3],"payout":6000}]}}
before=deepcopy(r);projected=deepcopy(r)
m={"id":"abc","eventId":"event","theoryNumber":"R123-01"}
apply_prediction(projected,{"axes":[4,2],"opponents":[3],"excluded":[1]},m)
assert r==before and projected["result"]==r["result"]
assert projected["winMain"]==4 and projected["winReturn"]==500 and projected["payout"]==6000
assert projected["modelMeta"]["indexDetail"]["prediction"]==projected["prediction"]
assert projected["modelMeta"]["labReplay"]["reconstructed"]
assert aggregate([{"races":[projected]}])[0]["winRecovery"]==500
assert aggregate([{"races":[projected]}])[0]["triRecovery"]==1000
r["modelMeta"]["labProduction"]={"originalPrediction":before["prediction"]}
assert baseline(r)==before["prediction"]
print("PASS immutable public reconstruction and consistent settlement")
