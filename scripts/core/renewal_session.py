"""Durable renewal session adapter, independent of the legacy coordinator.

All checkpoints are immutable, checksummed and plan-bound. A separate commit
can persist the completed boundary after promotion integration has been
verified. No automatic cutover or production adoption is performed here.
"""
from pathlib import Path
from copy import deepcopy
import re
from .renewal_round import make_plan,validate_plan,read_envelope,write_envelope,worker,merge
from .renewal_layout import fingerprint
from .renewal_boundary import validate_record
from .renewal_envelope import read_envelope_bytes
from .json_io import atomic_write_bytes
from .renewal_rules import INITIAL_UPDATED_RULES,ALL_COMMON_START_ROUND,common_rules

def check_worker(plan,mid,envelope):
    validate_plan(plan)
    if mid not in plan["tasks"] or envelope["planIdentity"]!=plan["identity"]:
        raise ValueError("unexpected worker or stale plan")
    r=envelope["result"]
    if r["modelId"]!=mid or r["sourceCommit"]!=plan["sourceCommit"] or r["rawCommit"]!=plan["rawCommit"] or r["runtime"]!=plan["runtime"]:
        raise ValueError("worker provenance mismatch")
    expected={t["id"] for t in plan["tasks"][mid]["theories"]}
    if set(r["records"])!=expected:raise ValueError("missing theory results")
    coverage=r["coverage"]
    if set(coverage)!={str(y) for y in plan["years"]} or any(not ids or len(set(ids))!=len(ids) for ids in coverage.values()):
        raise ValueError("invalid race coverage")
    counts={y:len(ids) for y,ids in coverage.items()}
    for tid,row in r["records"].items():
        if row["id"]!=tid or row["coverage"]!=coverage:raise ValueError("record identity mismatch")
        validate_record(row,plan["years"],counts,r["snapshot"])
        if set(row["predictions"])!=set(coverage):raise ValueError("missing predictions")
        for y,ids in coverage.items():
            picks=row["predictions"][y]
            if len(picks)!=len(ids) or any(len(p)<3 or len(set(p))!=len(p) or any(type(h) is not int or not 1<=h<=63 for h in p) for p in picks):
                raise ValueError("invalid prediction coverage")
    if plan.get("reviewPortable") and mid in {m["modelIdentity"] for m in plan["layout"]["models"]}:
        from .renewal_review import verify_inputs
        verify_inputs(r["reviewInputs"],coverage)
    return envelope

class Session:
    def __init__(self,directory,plan=None):
        self.directory=Path(directory)
        path=self.directory/"plan.json.gz"
        if path.exists():
            self.plan=read_envelope(path)
            if plan is not None and plan!=self.plan:raise ValueError("cannot replace a frozen session")
        elif plan is not None:
            validate_plan(plan)
            write_envelope(path,plan)
            self.plan=deepcopy(plan)
        else:raise FileNotFoundError("session not prepared")
        validate_plan(self.plan)

    def path(self,mid):
        if mid not in self.plan["tasks"] or not re.fullmatch(r"[a-f0-9]{64}",mid):raise ValueError("unknown model")
        return self.directory/"workers"/(mid+".json.gz")

    def accept(self,mid,envelope):
        check_worker(self.plan,mid,envelope)
        self._accept_verified(mid,envelope)

    def accept_file(self,source):
        # Check the exact bytes once; retain their original compression.
        # Never trust a filename or copy an unchecked artifact.
        data=Path(source).read_bytes()
        envelope=read_envelope_bytes(data)
        mid=envelope["result"]["modelId"]
        check_worker(self.plan,mid,envelope)
        self._accept_verified(mid,envelope,data)

    def _accept_verified(self,mid,envelope,compressed=None):
        path=self.path(mid)
        if path.exists():
            try:previous=check_worker(self.plan,mid,read_envelope(path))
            except (OSError,EOFError,ValueError,KeyError,TypeError):previous=None
            if previous is not None and previous!=envelope:raise ValueError("conflicting valid checkpoint")
            if previous==envelope:return
        if compressed is None:write_envelope(path,envelope)
        else:atomic_write_bytes(path,compressed)

    def pending(self):
        missing=[]
        for mid in sorted(self.plan["tasks"]):
            try:check_worker(self.plan,mid,read_envelope(self.path(mid)))
            except (OSError,EOFError,ValueError,KeyError,TypeError):missing.append(mid)
        return missing

    def compute(self,mid,root,cache):
        try:return check_worker(self.plan,mid,read_envelope(self.path(mid)))
        except (OSError,EOFError,ValueError,KeyError,TypeError):pass
        envelope=worker(self.plan,mid,root,cache)
        self.accept(mid,envelope)
        return envelope

    def finish(self,incumbent):
        # Read and fully validate each durable checkpoint once for merge;
        # do not decompress the same payload in pending() and then again.
        missing=[];envelopes=[]
        for mid in sorted(self.plan["tasks"]):
            try:envelopes.append(check_worker(self.plan,mid,read_envelope(self.path(mid))))
            except (OSError,EOFError,ValueError,KeyError,TypeError):missing.append(mid)
        if missing:
            print("RENEWAL INCOMPLETE",len(missing),flush=True)
            raise ValueError("incomplete session: "+",".join(missing))
        result=merge(self.plan,envelopes,incumbent)
        path=self.directory/"boundary.json.gz"
        if path.exists() and read_envelope(path)!=result:raise ValueError("conflicting boundary")
        write_envelope(path,result)
        return result

def incumbent_control(plan,event,root):
    """Replay the actually adopted frozen implementation, not a similar model."""
    import continuous_lab as lab
    import logic_lab as old
    from .adopted_runtime import replay
    from .prediction_fingerprint import PredictionFingerprint
    from update_races import validate_result_payload
    days={str(y):lab.read_year(plan["sourceCommit"],y) for y in plan["years"]}
    flat=[d for y in days for d in days[y]]
    picks=replay(root,event,flat,raw_commit=plan["rawCommit"])
    coverage={};yearly={};evidence={}
    for y,ds in days.items():
        ids=[];t=old.bucket();fp=PredictionFingerprint()
        for d in ds:
            for r in d["races"]:
                if lab.excluded(r):continue
                rid=r["raceId"];validate_result_payload(r["result"],rid)
                p=picks[rid];old.add(t,p,r["result"]);fp.add(d["date"],rid,p);ids.append(str(rid))
        coverage[y]=ids;yearly[y]=t;evidence[y]=fp.value()
    return {"sourceCommit":plan["sourceCommit"],"rawCommit":plan["rawCommit"],"coverage":coverage,
            "record":{"id":event["id"],"yearly":yearly},
            "provenance":{"kind":"frozen-adopted-replay","eventDigest":fingerprint(event),"fingerprints":evidence}}

def prepare_inputs(round_no,initial,previous=None):
    """Use the latest verified boundary only; never fall back to old parents."""
    if round_no==201:
        if initial["version"]!="renewal-initial-parents-v1" or initial["productionPromoted"] is not False:
            raise ValueError("verified initial parents required")
        return {"parents":deepcopy(initial["parents"]),"updated":deepcopy(INITIAL_UPDATED_RULES),
                "retired":{"A":[],"B":[],"C":[]}}
    if previous is None or previous["round"]!=round_no-1:
        raise ValueError("previous verified renewal boundary required")
    if "ruleState" in previous:
        from .renewal_operational_v2 import next_inputs
        return next_inputs(round_no,previous)
    updated=deepcopy(previous["commonReview"]["updated"])
    if round_no>=ALL_COMMON_START_ROUND:
        updated=common_rules(updated)
    return {"parents":deepcopy(previous["parents"]),"updated":updated,
            "retired":deepcopy(previous["retired"])}
