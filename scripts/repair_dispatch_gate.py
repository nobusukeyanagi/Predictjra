"""Bounded dispatch decision after a committed live-data acquisition.
Unknown research input revisions need a coverage check; cooldowns are respected.
No network and no writes. A live retry may dispatch at most once.
"""
import json,sys,time
from datetime import datetime,timezone
from pathlib import Path
from raw_acquisition_gate import COVERAGE,source_revision,needs_collection
from race_grade_backfill import races,stored,verified_grade,known,STORE

def live_gaps(*reports):
    return any(not isinstance(r,dict) or r.get("success") is not True or r.get("publishBlocked") or r.get("partial") or
               any(d.get("error") or d.get("fatalError") or d.get("partial") or d.get("success") is False or d.get("missingRaceIds") or d.get("unresolvedRaceIds") for d in r.get("dates",[])) for r in reports)

def grade_gaps(entries,records,attempts,at):
    return any(not verified_grade(records.get(rid),day) and not known(race) and at-float(attempts.get(rid[2:10],0))>=21600
               for rid,(day,race) in entries.items())

def read(path,default=None):
    try:return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError,ValueError):return default

def main():
    try:raw=needs_collection(read(COVERAGE,{}),source_revision(),datetime.now(timezone.utc))
    except Exception:raw=True
    try:grade=grade_gaps(races(),stored(),read(STORE/"attempts.json",{}),time.time())
    except Exception:grade=True
    live=live_gaps(*(read(p) for p in sys.argv[1:]))
    print(json.dumps({"raw":bool(raw),"grade":bool(grade),"live":bool(live)}))

if __name__=="__main__":main()
