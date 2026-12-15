"""Persist the verified handoff in a local checkout; Git publishes it atomically.

No network or production writes outside the supplied store. The workflow
must publish all paths in one non-force commit, checking the live hold first.
"""
from pathlib import Path
from .renewal_handoff import validate
from .renewal_envelope import write_envelope
from .json_io import read_json,write_json

def persist(store,bundle,maintenance):
    store=Path(store)
    n=bundle["round"];limit=maintenance.get("pauseAfterRound")
    if maintenance.get("renewalOperationalReady") is not True or (limit is not None and (type(limit) is not int or n>limit)):
        raise ValueError("maintenance hold")
    state=read_json(store/"state.json");production=read_json(store/"promotion"/"production.json")
    validate(bundle,state,production)
    rp=store/"rounds"/str(n);session=store/"renewal_sessions"/str(n)
    paths=[(rp/"plan.json",bundle["plan"]),(rp/"report.json",bundle["report"]),
           (store/"latest.json",bundle["report"]),
           (store/"promotion"/"decisions"/f"{n}.json",bundle["decision"]),
           (store/"promotion"/"summary.json",bundle["decision"]),
           (store/"promotion"/"production.json",bundle["production"])]
    # Conflicting immutable records must never be replaced.
    for path,value in paths[:2]+paths[3:4]:
        if path.exists() and read_json(path)!=value:raise ValueError("conflicting immutable record "+str(path))
    for path,value in paths:write_json(path,value)
    write_envelope(session/"boundary.json.gz",bundle["boundary"])
    write_envelope(session/"handoff.json.gz",bundle)
    # State pointer last. The caller commits all paths, or none.
    write_json(store/"state.json",bundle["nextState"])
