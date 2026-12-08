#!/usr/bin/env python3
"""Offline regressions for the durable historical backfill."""
from datetime import date, timedelta
import tempfile
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import resumable_history as h
from test_build_history_cache_backfill import sample_result, sample_payout


def main():
    year = 2022
    # Calendar links can be relative, absolute, duplicate, or have fragments.
    first = date(year, 1, 1)
    days = [first + timedelta(days=i) for i in range(365)
            if (first + timedelta(days=i)).weekday() in (5, 6)]
    html = "".join(f'<a href="./{d:%m%d}/index.html#race">meeting</a>' for d in days)
    assert h.calendar_dates(html, year) == [d.isoformat() for d in days]
    try:
        h.calendar_dates('<a href="0105/index.html">day</a>', year)
    except ValueError:
        pass
    else:
        raise AssertionError("Partial annual calendar accepted")

    viewer = """<h1>2022年7月2日（土）</h1><nav>2回福島1日 3回小倉1日</nav>
    <h2>2回福島1日</h2>""" + "".join(f"<div>{i} R</div>" for i in range(1, 13))
    viewer += "<h2>3回小倉1日</h2>" + "".join(f"<div>{i} R</div>" for i in range(1, 13))
    ids = h.viewer_race_ids(viewer, date(2022, 7, 2))
    assert len(ids) == 24 and "202203020101" in ids and "202210030112" in ids

    rid = "202206010101"
    day = "2022-01-05"
    result = sample_result(rid, day)
    payout = sample_payout(rid)
    h.validated_pair(result, payout, rid, day)
    dead = result.copy()
    dead.loc[dead.horse_number == 2, "finish_position"] = 1
    dead_payout = pd.concat([payout, pd.DataFrame([
        {"race_id": rid, "bet_type": "単勝", "combination": "2", "amount": 200},
        {"race_id": rid, "bet_type": "三連単", "combination": "2-1-3", "amount": 3000},
    ])], ignore_index=True)
    h.validated_pair(dead, dead_payout, rid, day)
    try:
        h.validated_pair(dead, dead_payout.iloc[:-1], rid, day)
    except ValueError:
        pass
    else:
        raise AssertionError("Missing dead heat payout accepted")

    with tempfile.TemporaryDirectory() as tmp, patch.object(h, "STORE", Path(tmp)), patch.dict(h.TOTALS, {year: 1}):
        h.write(h.plan_path(year), {"dates": [day]})
        assert h.state(year)["validatedRaces"] == 0
        pair = {"result": result.to_csv(index=False), "payout": payout.to_csv(index=False), "source": "archive"}
        h.write(h.day_path(year, day), {"expected": [rid], "pairs": {}, "errors": {rid: "retry"}})
        assert not h.state(year)["complete"]
        h.write(h.day_path(year, day), {"expected": [rid], "pairs": {rid: pair}, "errors": {}})
        assert h.state(year)["complete"]
        r, p, card = h.decode(pair, rid, day)
        assert len(r) == len(card) == 12 and len(p) == 2
        assert not (h.facts.PROHIBITED_CURRENT_COLUMNS & set(card.columns))
        with patch.object(h, "obtain", side_effect=AssertionError("Complete races must not be fetched")):
            h.acquire(year, Path(tmp), 1)
    print("PASS resumable history calendar, exact payouts, checkpoint and resume tests")


if __name__ == "__main__":
    main()
