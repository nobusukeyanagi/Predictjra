#!/usr/bin/env python3
"""Published main/second/opponent settlement: all permutations and dead heats."""
from copy import deepcopy
from itertools import permutations
import settlement_rules as s

p = {"axes": [1, 2], "opponents": [3, 4]}
for combo in permutations([1, 2, 3]):
    assert s.covered(p, combo)
for combo in ([1, 2, 5], [1, 3, 4], [2, 3, 4], [1, 2, 2], [1, 2], [1, 2, 3, 4]):
    assert not s.covered(p, combo)
r = {"prediction": p, "winMain": 2, "winReturn": 999, "payout": 0,
     "result": {"places": [[2], [1], [3]], "winPayouts": [{"horses": [2], "payout": 500}],
                "trifectas": [{"horses": [2, 1, 3], "payout": 1500}]}}
before = deepcopy(r)
s.normalize(r)
assert r["winMain"] == 1 and r["winReturn"] == 0 and r["payout"] == 1500 and r["stake"] == 1200
assert r["prediction"] == before["prediction"] and r["result"] == before["result"]
assert s.normalize(deepcopy(r)) == r
result = {"places": [[1], [2], [5]], "winPayouts": [{"horses": [1], "payout": 380}],
          "trifectas": [{"horses": [1, 2, 5], "payout": 1000}]}
assert s.amounts(p, result) == (1, 380, 0)
dead = {"places": [[1, 2], [3]], "winPayouts": [{"horses": [1], "payout": 280}, {"horses": [2], "payout": 320}],
        "trifectas": [{"horses": [1, 2, 3], "payout": 1200}, {"horses": [2, 1, 3], "payout": 1450}]}
assert s.amounts(p, dead) == (1, 280, 2650)
assert s.fields(p)["status"] == "pending"
print("PASS first-axis single win, six permutations, uncovered combos, dead heats, idempotency")
