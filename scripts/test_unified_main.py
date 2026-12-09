#!/usr/bin/env python3
from copy import deepcopy
import unified_main as u
import settlement_rules as s

p = {"axes": [1, 2], "opponents": [3, 4], "excluded": [5]}
assert u.promote(p, 1) == p
assert u.promote(p, 2)["axes"] == [2, 1]
assert u.promote(p, 3) == {"axes": [3, 2], "opponents": [1, 4], "excluded": [5]}
try:
    u.promote(p, 5)
except ValueError:
    pass
else:
    raise AssertionError("Danger horse promoted")
r = {"raceId": "202606010101", "horseCount": 5, "prediction": deepcopy(p), "danger": [5],
     "result": {"places": [[3], [2], [1]], "winPayouts": [{"horses": [3], "payout": 420}],
                "trifectas": [{"horses": [3, 2, 1], "payout": 2100}]},
     "modelMeta": {"nonStarters": [3], "indexDetail": {"horses": [{"no": 1}], "prediction": deepcopy(p)}}}
class Probe:
    def decide(self, day, row):
        assert "result" not in row
        assert "nonStarters" not in row["modelMeta"]
        return 3, {"main": 3, "action": "policy", "actionMains": {"policy": 3}}, [{}]
main, payload, rows = u.rolling_decision(Probe(), "2026-01-04", r)
u.apply_choice(r, main, payload, retrospective=True)
assert r["prediction"]["axes"] == [3, 2] and r["winMain"] == 3
assert r["winReturn"] == 420 and r["payout"] == 2100
assert r["modelMeta"]["indexDetail"]["prediction"] == r["prediction"]
assert r["modelMeta"]["unifiedMain"]["basePrediction"] == p
assert r["modelMeta"]["singleWin"]["actionReturns"]["policy"] == 4.2
assert r["historicalReconstruction"]
before = deepcopy(r)
s.normalize(r)
assert r == before
u.apply_choice(r, 1, {"main": 1})
assert r == before
print("PASS unified single-win/trifecta main, pre-race boundary and preservation")
