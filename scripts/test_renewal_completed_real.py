"""Read-only real-data verification of the latest completed shared-rule round.

Verify the stored transaction against its exact preceding committed state.
Re-evaluate the winner's entire model bank with current code, independently
replay the winner, and exercise persistence in a temporary directory.
Never plan the next round, register an adoption, or write canonical data.
"""
import json
import subprocess
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from core.json_io import read_json, write_json
from core.renewal_envelope import read_envelope
from core.renewal_handoff import validate
from core.renewal_inference import verify_replay
from core.renewal_layout import fingerprint
from core.renewal_persistence import persist
from core.renewal_report import prepare_records
from core.renewal_round import validate_plan
from core.renewal_worker import evaluate_model
from core.frozen_raw_days import reader
import continuous_lab as lab

ROOT = Path(__file__).resolve().parents[1]
BASE = "data/history_cache/continuous_lab"
STORE = ROOT / BASE


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def previous_json(commit, path):
    return json.loads(git("show", commit + "^:" + BASE + "/" + path))


def main():
    state = read_json(STORE / "state.json")
    n = state["round"] - 1
    assert n >= 290, "current allocation fixture required"
    session = STORE / "renewal_sessions" / str(n)
    plan = validate_plan(read_envelope(session / "plan.json.gz"))
    boundary = read_envelope(session / "boundary.json.gz")
    bundle = read_envelope(session / "handoff.json.gz")
    report = read_json(STORE / "rounds" / str(n) / "report.json")
    public = read_json(STORE / "rounds" / str(n) / "plan.json")
    assert plan["round"] == boundary["round"] == bundle["round"] == n
    assert plan["identity"] == boundary["planIdentity"] == bundle["planIdentity"]
    assert bundle["boundary"] == boundary and bundle["report"] == report
    assert bundle["plan"] == public and bundle["nextState"] == state
    assert read_json(STORE / "latest.json") == report
    assert read_json(STORE / "promotion" / "decisions" / f"{n}.json") == bundle["decision"]
    commit = git("log", "-1", "--format=%H", "--", str((session / "handoff.json.gz").relative_to(ROOT)))
    assert commit
    before = previous_json(commit, "state.json")
    production = previous_json(commit, "promotion/production.json")
    validate(bundle, before, production)

    # Reconstruct all public records and adoption evidence without altering
    # the saved report or the historical research runtime identity.
    incumbent = deepcopy(report["controls"][boundary["adoption"]["incumbentId"]])
    for key in ("development", "check"):
        incumbent.pop(key, None)
    proof = {**boundary["independentReplay"], "planIdentity": plan["identity"],
             "boundaryDigest": fingerprint(boundary),
             "modelId": boundary["selected"]["modelId"], "productionPromoted": False}
    p, r = prepare_records(plan, boundary, incumbent, report["baseline"]["yearly"], proof)
    r["productionPromoted"] = report["productionPromoted"]
    assert p == public and r == report

    with TemporaryDirectory(prefix="predictjra-completed-check-") as tmp:
        target = Path(tmp) / "isolated"
        write_json(target / "state.json", before)
        write_json(target / "promotion" / "production.json", production)
        # Only the isolated copy may accept a transaction. A hold before that
        # round must refuse it, and must not write any report.
        try:
            persist(target, bundle, {"renewalOperationalReady": True, "pauseAfterRound": n - 1})
        except ValueError:
            pass
        else:
            raise AssertionError("maintenance hold bypassed")
        assert not (target / "rounds").exists()
        persist(target, bundle, {"renewalOperationalReady": True, "pauseAfterRound": n})
        assert read_json(target / "state.json") == state
        assert read_json(target / "latest.json") == report
        assert read_json(target / "promotion" / "production.json") == bundle["production"]
        assert read_envelope(target / "renewal_sessions" / str(n) / "handoff.json.gz") == bundle

        # Recompute the selected model's complete candidate bank on the same
        # frozen race/raw revisions with the current implementation.
        winner = report["champion"]
        mid = winner["modelId"]
        task = plan["tasks"][mid]
        computed = evaluate_model(
            task["model"], task["theories"],
            source_commit=plan["sourceCommit"], raw_commit=plan["rawCommit"],
            years=plan["years"], root=ROOT, cache=Path(tmp) / "cache",
        )
        rows = [row for row in report["ranked"] if row["modelId"] == mid]
        assert len(rows) == 12 and computed["modelId"] == mid
        assert all(computed["records"][row["id"]]["yearly"] == row["yearly"] for row in rows)
        days = [d for year in plan["years"] for d in lab.read_year(plan["sourceCommit"], year)]
        actual = verify_replay(task["model"], winner["spec"]["rule"], days,
                               computed["records"][winner["id"]], reader(ROOT, plan["rawCommit"]))
        assert actual["yearly"] == winner["yearly"]
        assert actual["predictionFingerprints"] == winner["predictionFingerprints"]
        assert actual["exactPicksVerified"] == sum(boundary["raceCounts"].values())

    print("PASS completed real round", n, f"{report['candidateCount']} stored records, 12 recomputed theories,",
          actual["exactPicksVerified"], "exact winner picks, isolated persistence and hold", flush=True)


if __name__ == "__main__":
    main()
