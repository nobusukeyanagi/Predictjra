#!/usr/bin/env python3
"""Regression tests for historical gap recovery and public completeness."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import audit_2026_history as audit
import verify_public_history as verify


def sample():
    return {"raceId": "202606010101", "venue": "中山", "raceNo": 1,
            "prediction": {"axes": [1, 2], "opponents": [3, 4, 5]},
            "winMain": 2, "modelMeta": {"original": "preserved"}}


def result():
    return {"places": [[2], [1], [3]], "winPayouts": [{"horses": [2], "payout": 420}],
            "trifectas": [{"horses": [2, 1, 3], "payout": 2340}]}


def main():
    r = sample()
    old = deepcopy(r)
    fixed = audit.fix_result(r, result(), "test")
    assert r == old and fixed["prediction"] == old["prediction"]
    assert fixed["modelMeta"]["original"] == old["modelMeta"]["original"] and fixed["winMain"] == 1
    assert audit.settled(fixed) and fixed["winReturn"] == 0 and fixed["payout"] == 2340
    bad = deepcopy(fixed)
    bad["winReturn"] += 100
    assert not audit.settled(bad)
    debut = audit.fix_result({"raceId": "202606010102", "predictionDisabled": True}, result(), "test")
    assert audit.settled(debut) and not debut["prediction"] and debut["winStake"] == 0

    day = "2026-01-04"
    data = {"days": [{"date": day, "races": [fixed]}]}
    coverage = {"dates": [day], "expectedByDate": {day: [r["raceId"]]}, "cutoff": audit.CUTOFF}
    with TemporaryDirectory() as tmp, patch.object(audit, "COVERAGE", Path(tmp) / "coverage.json"):
        assert audit.report(deepcopy(coverage), data)["complete"]
        assert not audit.report(deepcopy(coverage), {"days": []})["complete"]
        assert not audit.report(deepcopy(coverage), {"days": [{"date": day, "races": [bad]}]})["complete"]
    assert verify.check_live(data, coverage)["raceCount"] == 1
    for invalid in ({"days": []}, {"days": [{"date": day, "races": [bad]}]},
                    {"days": [{"date": day, "races": [fixed, fixed]}]}):
        try:
            verify.check_live(invalid, coverage)
        except ValueError:
            pass
        else:
            raise AssertionError("Incomplete/invalid public dataset accepted")
    print("PASS 2026 gap settlement, preservation, and public coverage contracts")


if __name__ == "__main__":
    main()
