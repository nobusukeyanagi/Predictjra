"""Read-only, standard-library cutover validation."""
from .renewal_layout import fingerprint,heat_for_round,ROLES
from .renewal_rule_state_v2 import validate_state,rule_snapshot
from .renewal_envelope import read_envelope
from .json_io import read_json
import math,re

VERSION="renewal-rule-cutover-v2"

def verify_seed(store,n,previous,seed=None):
    if seed is None:seed=read_envelope(store/"renewal_rule_v2_seed.json.gz")
    if previous is None or previous["round"]!=n-1 or seed["version"]!=VERSION or seed["priorBoundaryDigest"]!=fingerprint(previous):
        raise ValueError("stale cutover boundary")
    state=validate_state(seed["ruleState"])
    if state["nextRound"]!=n or set(seed["selections"])!=set("ABC") or set(seed["sources"])!=set("ABC"):
        raise ValueError("incomplete cutover")
    for r in range(n-3,n):
        h=heat_for_round(r);source=seed["sources"][h]
        report=read_json(store/"rounds"/str(r)/"report.json")
        boundary=read_envelope(store/"renewal_sessions"/str(r)/"boundary.json.gz")
        if (source["round"]!=r or source["reportDigest"]!=fingerprint(report)
            or source["boundaryDigest"]!=fingerprint(boundary) or report["renewalBoundaryDigest"]!=source["boundaryDigest"]
            or state["heats"][h]["round"]!=r):
            raise ValueError("stale cutover research evidence")
        archive=seed["archiveEvidence"][h];replays=seed["independentReplayDigests"][h]
        if (archive["reportDigest"]!=source["reportDigest"] or archive["boundaryDigest"]!=source["boundaryDigest"]
            or archive["candidateCount"]!=108 or archive["predictionCount"]!=108*sum(boundary["raceCounts"].values())
            or len(archive["workerDigests"])!=9 or set(archive["workerDigests"])!=set(replays)
            or any(not re.fullmatch(r"[a-f0-9]{64}",d) for d in [*archive["workerDigests"].values(),*replays.values()])):
            raise ValueError("incomplete archived and independent replay proof")
        if not isinstance(seed["historicalChanges"][h],dict):raise ValueError("missing migration delta audit")
        selection=seed["selections"][h];row=state["heats"][h]
        if rule_snapshot(r,selection,row["previousBank"])!=row:raise ValueError("seed parent mismatch")
        if set(selection["metrics"])!={b["id"] for b in row["previousBank"]}:raise ValueError("incomplete seed metrics")
        for role in ROLES:
            v=selection["metrics"][row["parentIds"][role]]["selectedMetric"]
            if not isinstance(v,(int,float)) or not math.isfinite(v):raise ValueError("invalid seed metric")
    return seed
