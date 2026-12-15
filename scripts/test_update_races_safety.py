#!/usr/bin/env python3
"""Regression tests for fail-closed live result updates."""
from __future__ import annotations

from datetime import date

import update_races as legacy
import update_races_v2 as updater

TARGET = date(2026, 8, 16)
RID1 = "202601010801"
RID2 = "202601010802"


def sample_result(combo=(1, 2, 3), payout=2380):
    return {
        "places": [[1], [2], [3]],
        "winPayouts": [{"horses": [1], "payout": 380}],
        "trifectas": [{"horses": list(combo), "payout": payout}],
    }


def sample_race(rid: str):
    return {
        "raceId": rid,
        "venue": "札幌",
        "raceNo": int(rid[-2:]),
        "horseCount": 12,
        "horseFrames": legacy.jra_frame_map(12),
        "prediction": {"axes": [1, 2], "opponents": [3, 4, 5, 6, 7]},
        "status": "pending",
        "payout": 0,
        "trifectaPayouts": [],
    }


def sample_data(*rids: str):
    return {
        "days": [{
            "date": TARGET.isoformat(),
            "races": [sample_race(rid) for rid in rids],
        }]
    }


def test_result_requires_prepared_day() -> None:
    diagnostics = {"races": []}
    try:
        updater.result_day({"days": []}, TARGET, diagnostics)
    except RuntimeError as exc:
        assert "never creates predictions" in str(exc)
    else:
        raise AssertionError("result mode must fail when prepare was not completed")
    assert diagnostics["publishBlocked"] is True


def test_partial_result_does_not_mutate_day() -> None:
    data = sample_data(RID1, RID2)
    diagnostics = {"races": []}
    original_fetch = legacy.fetch_result
    original_cancel = legacy.confirm_cancelled_race
    try:
        def fake_fetch(rid, _target):
            if rid == RID1:
                return sample_result(), "test"
            return None, "none"
        legacy.fetch_result = fake_fetch
        legacy.confirm_cancelled_race = lambda *_args: (False, "")
        try:
            updater.result_day(data, TARGET, diagnostics)
        except RuntimeError as exc:
            assert RID2 in str(exc)
        else:
            raise AssertionError("partial result update must fail closed")
    finally:
        legacy.fetch_result = original_fetch
        legacy.confirm_cancelled_race = original_cancel

    races = data["days"][0]["races"]
    assert [r["status"] for r in races] == ["pending", "pending"]
    assert diagnostics["publishBlocked"] is True
    assert diagnostics["unresolvedRaceIds"] == [RID2]


def test_confirmed_cancellation_is_removed_only_after_full_resolution() -> None:
    data = sample_data(RID1, RID2)
    diagnostics = {"races": []}
    original_fetch = legacy.fetch_result
    original_cancel = legacy.confirm_cancelled_race
    try:
        legacy.fetch_result = lambda rid, _target: (
            (sample_result(), "test") if rid == RID1 else (None, "none")
        )
        legacy.confirm_cancelled_race = lambda rid, _target: (
            (True, "test://jra") if rid == RID2 else (False, "")
        )
        changed = updater.result_day(data, TARGET, diagnostics)
    finally:
        legacy.fetch_result = original_fetch
        legacy.confirm_cancelled_race = original_cancel

    assert changed == 2
    races = data["days"][0]["races"]
    assert [r["raceId"] for r in races] == [RID1]
    assert races[0]["status"] == "hit"
    assert diagnostics["publishBlocked"] is False
    assert diagnostics["cancelledRaces"] == [{"raceId": RID2, "source": "test://jra"}]


def test_result_payout_mismatch_is_rejected() -> None:
    legacy.validate_result_payload(sample_result(), RID1)
    bad = sample_result(combo=(1, 3, 2))
    try:
        legacy.validate_result_payload(bad, RID1)
    except ValueError as exc:
        assert "conflicts" in str(exc)
    else:
        raise AssertionError("contradictory trifecta payout must be rejected")


def test_single_win_is_stored_even_when_trifecta_misses() -> None:
    data = sample_data(RID1)
    # Opponent 3 is removed so the official 1-2-3 trifecta is not covered,
    # while main horse 1 still wins the 100-yen win bet.
    data["days"][0]["races"][0]["prediction"] = {
        "axes": [1, 2], "opponents": [4, 5, 6, 7, 8]
    }
    diagnostics = {"races": []}
    original_fetch = legacy.fetch_result
    try:
        legacy.fetch_result = lambda *_args: (sample_result(), "test")
        updater.result_day(data, TARGET, diagnostics)
    finally:
        legacy.fetch_result = original_fetch
    race = data["days"][0]["races"][0]
    assert race["status"] == "miss"
    assert race["payout"] == 0
    assert race["winReturn"] == 380
    assert race["winStake"] == 100



def test_single_win_uses_published_main() -> None:
    data = sample_data(RID1)
    race = data["days"][0]["races"][0]
    race["prediction"] = {"axes": [1, 3], "opponents": [2, 4, 5, 6, 7]}
    race["winMain"] = 2
    race["modelMeta"] = {
        "singleWin": {
            "version": "predictjra-single-win-runtime-v91",
            "main": 2,
            "action": "policy",
            "actionMains": {"policy": 2},
        }
    }
    result = {
        "places": [[2], [1], [3]],
        "winPayouts": [{"horses": [2], "payout": 510}],
        "trifectas": [{"horses": [2, 1, 3], "payout": 4100}],
    }
    diagnostics = {"races": []}
    original_fetch = legacy.fetch_result
    try:
        legacy.fetch_result = lambda *_args: (result, "test")
        updater.result_day(data, TARGET, diagnostics)
    finally:
        legacy.fetch_result = original_fetch
    out = data["days"][0]["races"][0]
    assert out["winReturn"] == 0
    assert out["winMain"] == 1
    assert out["payout"] == 4100
    assert out["modelMeta"]["singleWin"]["actionReturns"]["published-main"] == 0


def test_debut_result_only_has_no_prediction_or_stake() -> None:
    race = sample_race(RID1)
    race.update({
        "raceName": "2歳新馬",
        "prediction": None,
        "danger": [],
        "predictionDisabled": True,
        "predictionDisabledReason": "新馬戦",
        "stake": 0,
        "winStake": 0,
    })
    data = {"days": [{"date": TARGET.isoformat(), "races": [race]}]}
    diagnostics = {"races": []}
    original_fetch = legacy.fetch_result
    try:
        legacy.fetch_result = lambda *_args: (sample_result(), "test")
        updater.result_day(data, TARGET, diagnostics)
    finally:
        legacy.fetch_result = original_fetch
    out = data["days"][0]["races"][0]
    assert out["status"] == "result-only"
    assert out["prediction"] is None
    assert out["stake"] == 0
    assert out["winStake"] == 0
    assert out["result"]["winPayouts"][0]["payout"] == 380


def test_win_payout_parser_and_validation() -> None:
    from bs4 import BeautifulSoup
    html = """
    <table>
      <tr><th>単勝</th><td>1</td><td>380円</td><td>3人気</td></tr>
    </table>
    """
    wins = legacy.parse_win_payouts_generic(BeautifulSoup(html, "lxml"))
    assert wins == [{"horses": [1], "payout": 380}]
    legacy.validate_result_payload(sample_result(), RID1)


def test_jra_program_parser_does_not_create_cancelled_notice_race() -> None:
    html = """
    <html><body>
      <div>2026年8月16日</div>
      <h2>1回札幌8日</h2>
      <div>1レース</div><div>2レース</div><div>3レース</div>
      <div>札幌競馬は第4レース以降を取りやめ</div>
    </body></html>
    """
    ids = legacy.extract_jra_calendar_race_ids(html, TARGET)
    assert ids == ["202601010801", "202601010802", "202601010803"]
    assert "202601010804" not in ids


def test_structured_payout_cells_with_icon_separators() -> None:
    from bs4 import BeautifulSoup
    html = """
    <table>
      <tr><th>着順</th><th>馬番</th></tr>
      <tr><td>1</td><td>1</td></tr>
      <tr><td>2</td><td>2</td></tr>
      <tr><td>3</td><td>3</td></tr>
    </table>
    <table>
      <tr><th>単勝</th><td>1</td><td>380</td><td>3</td></tr>
      <tr><th>3連単</th><td><span>1</span><i></i><span>2</span><i></i><span>3</span></td><td>2,380</td><td>7</td></tr>
    </table>
    """
    result = legacy.parse_result_generic(html)
    assert result is not None
    assert result["winPayouts"] == [{"horses": [1], "payout": 380}]
    assert result["trifectas"] == [{"horses": [1, 2, 3], "payout": 2380}]
    legacy.validate_result_payload(result, RID1)


def test_recovery_queue_rotates_and_ignores_finalized_results() -> None:
    from recover_results import pending_days
    complete = sample_race(RID1)
    complete.update(status="hit", result=sample_result(), winReturn=380)
    data = {"days": [
        {"date": "2026-09-05", "races": [sample_race(RID1)]},
        {"date": "2026-09-06", "races": [sample_race(RID2)]},
        {"date": "2026-09-07", "races": [complete]},
        {"date": "2026-12-31", "races": [sample_race(RID2)]},
    ]}
    attempts = {"2026-09-05": {"lastAttempt": "2026-12-07T10:00:00+09:00"}}
    assert pending_days(data, date(2026, 12, 7), attempts) == ["2026-09-06", "2026-09-05"]



def test_progressive_seed_keeps_known_races_and_is_idempotent():
    from progressive_live_update import seed
    data = sample_data(RID1)
    original = data["days"][0]["races"][0].copy()
    assert seed(data, TARGET, [RID1, RID2], "fixture") == 1
    assert seed(data, TARGET, [RID1, RID2], "fixture") == 0
    races = data["days"][0]["races"]
    assert races[0] == original
    assert races[1]["raceId"] == RID2
    assert races[1]["predictionDisabledReason"] == "情報取得中"
    assert races[1]["prediction"] is None
    assert races[1]["stake"] == 0


def test_progressive_prepare_preserves_date_when_fetch_fails():
    from unittest.mock import patch
    from progressive_live_update import seed
    data = {"days": []}
    seed(data, TARGET, [RID1, RID2], "fixture")
    diag = {"races": []}
    with patch.object(updater, "before_race_day", return_value=True), patch.object(legacy,"fetch_entries",side_effect=RuntimeError("fixture outage")), patch.object(updater,"load_market_history",return_value={}):
        updater.prepare_day(data,TARGET,diag,progressive=True,discovery=([RID1,RID2],"fixture"))
    assert len(data["days"][0]["races"]) == 2
    assert diag["partial"] and not diag["publishBlocked"]
    assert all(r["prediction"] is None and r["stake"] == 0 for r in data["days"][0]["races"])


def test_progressive_results_keep_unresolved_and_publish_verified():
    from unittest.mock import patch
    data = sample_data(RID1,RID2)
    diag = {"races": []}
    with patch.object(legacy,"fetch_result",side_effect=lambda rid,target:(sample_result(),"fixture") if rid==RID1 else (None,"none")), patch.object(legacy,"confirm_cancelled_race",return_value=(False,"")), patch.object(updater,"load_market_history",return_value={}), patch.object(updater,"apply_market_updates",return_value=0):
        assert updater.result_day(data,TARGET,diag,progressive=True)==1
    rows={r["raceId"]:r for r in data["days"][0]["races"]}
    assert rows[RID1]["status"]=="hit"
    assert rows[RID2]["status"]=="pending"
    assert diag["partial"] and not diag["publishBlocked"]
    assert diag["unresolvedRaceIds"]==[RID2]


def test_progressive_missed_prediction_is_result_only():
    from unittest.mock import patch
    race = updater.pending_card(RID1,"fixture",entries=[{"horse":n,"name":str(n)} for n in range(1,13)],entry_source="fixture")
    data={"days":[{"date":TARGET.isoformat(),"races":[race]}]}
    diag={"races":[]}
    with patch.object(legacy,"fetch_result",return_value=(sample_result(),"fixture")), patch.object(updater,"load_market_history",return_value={}), patch.object(updater,"apply_market_updates",return_value=0):
        updater.result_day(data,TARGET,diag,progressive=True)
    out=data["days"][0]["races"][0]
    assert out["prediction"] is None and out["status"]=="result-only"
    assert out["predictionDisabledReason"]=="事前予想未公開"
    assert out["stake"]==out["winStake"]==0


def test_verified_post_settlement_payload():
    from copy import deepcopy
    from core.post_settlement import POST_SETTLEMENT_DISQUALIFICATIONS
    from settlement_rules import amounts
    for rid,e in POST_SETTLEMENT_DISQUALIFICATIONS.items():
        result={"places":[[n] for n in e["top"]],"settledPlaces":[[n] for n in e["settled"]],
                "winPayouts":[{"horses":[e["settled"][0]],"payout":e["win"]}],
                "trifectas":[{"horses":list(e["settled"]),"payout":e["tri"]}]}
        legacy.validate_result_payload(result,rid)
        assert amounts({"axes":list(e["settled"][:2]),"opponents":[e["settled"][2]]},result)==(3,e["win"],e["tri"])
        for wrong_id,bad in [(RID1,result),(rid,{k:v for k,v in result.items() if k!="settledPlaces"}),(rid,deepcopy(result))]:
            if bad is not result and "settledPlaces" in bad:bad["trifectas"][0]["payout"]+=10
            try:legacy.validate_result_payload(bad,wrong_id)
            except ValueError:pass
            else:raise AssertionError("unverified settlement accepted")


if __name__ == "__main__":
    tests = [
        test_verified_post_settlement_payload,
        test_result_requires_prepared_day,
        test_partial_result_does_not_mutate_day,
        test_confirmed_cancellation_is_removed_only_after_full_resolution,
        test_result_payout_mismatch_is_rejected,
        test_single_win_is_stored_even_when_trifecta_misses,
        test_single_win_uses_published_main,
        test_debut_result_only_has_no_prediction_or_stake,
        test_win_payout_parser_and_validation,
        test_jra_program_parser_does_not_create_cancelled_notice_race,
        test_structured_payout_cells_with_icon_separators,
        test_recovery_queue_rotates_and_ignores_finalized_results,
        test_progressive_seed_keeps_known_races_and_is_idempotent,
        test_progressive_prepare_preserves_date_when_fetch_fails,
        test_progressive_results_keep_unresolved_and_publish_verified,
        test_progressive_missed_prediction_is_result_only,
    ]
    for test in tests:
        test()
        print(f"PASS {test.__name__}")
    print(f"OK: {len(tests)} live-update safety regression tests passed")
