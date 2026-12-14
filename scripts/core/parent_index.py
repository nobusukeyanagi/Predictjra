"""Rebuildable incremental parent candidate index; reports remain authoritative."""
import hashlib
import heapq
import json
import math
import sqlite3
import subprocess
from collections import defaultdict
from contextlib import closing
from pathlib import Path

from core.research_generation import better_exploration, temporal_profile, prediction_key, PARENT_POOLS
from core.research_metrics import ranked_for_research, research_score

VERSION = 1

def encode(value):
    return json.dumps(value, separators=(",", ":"), sort_keys=True)

def normalize(category, entry, spec_id):
    spec=entry["spec"];score=entry["score"]
    if score is None or not math.isfinite(score) or not spec.get("family"):
        return None
    family="index" if spec.get("family")=="expanded" else "selection"
    if category and category not in (family,family+"-evolve",family+"-explore"):
        return None
    source=category if category in (family+"-evolve",family+"-explore") else entry.get("category")
    if source not in (family+"-evolve",family+"-explore"):source=None
    return {**entry,"id":spec_id(spec),"category":source}

def family_of(entry):
    return "index" if entry["spec"].get("family")=="expanded" else "selection"

def retain(previous, item):
    if previous is None or item["score"]>previous["score"] or (item["score"]==previous["score"] and any(item.get(k) and not previous.get(k) for k in ("temporal","predictionKey","sample","category"))):
        return dict(item)
    return previous

def reduce_events(events, winner=None, exploration=None):
    # Match the original report-order replacement and snapshot-local gap rules.
    winner=dict(winner) if winner else None
    for kind,value in events:
        if kind=="record":
            exploration=better_exploration(exploration,value)
            winner=retain(winner,value)
        elif winner and value[0] and winner.get("snapshot")==value[0]:
            winner["neighborGap"]=max(winner.get("neighborGap",0.),value[1])
    return winner,exploration

def report_events(report, years, spec_id, default_years):
    events=defaultdict(list)
    if report.get("developmentYears",list(default_years))!=list(years):
        return events
    snapshot=report.get("researchManifest",{}).get("historicalFingerprint")
    for record in ranked_for_research(report):
        item=normalize(record.get("category"),{"spec":record["spec"],"score":research_score(record),
             "temporal":temporal_profile(record,years),"snapshot":snapshot,
             "predictionKey":prediction_key(record,years),"sample":record.get("researchPredictionSample")},spec_id)
        if item:events[item["id"]].append(("record",item))
    for probe in report.get("generationDiagnostics",{}).get("localEvidence",[]):
        for key in (probe["parentId"],probe["childId"]):
            events[key].append(("gap",(snapshot,abs(probe["scoreGap"]))))
    return events

def report_tokens(root, paths):
    # Use Git blob identities for unchanged tracked files; never use checkout
    # mtimes as a cross-run cache key. Local modifications are content-hashed.
    root=Path(root)
    tracked={};dirty=set()
    pattern=":(glob)data/history_cache/continuous_lab/**/report.json"
    try:
        def git(*args):
            return subprocess.check_output(["git",*args],cwd=root,stderr=subprocess.DEVNULL)
        for item in git("ls-files","-s","-z","--",pattern).split(b"\0"):
            if not item:continue
            meta,name=item.split(b"\t",1)
            _,blob,stage=meta.decode().split()
            if stage=="0":tracked[name.decode()]=blob
        dirty={x.decode() for x in git("diff","--name-only","-z","HEAD","--",pattern).split(b"\0") if x}
    except (OSError,subprocess.CalledProcessError,ValueError):
        tracked={};dirty=set()
    result={}
    for path in paths:
        if not path.is_file():continue
        try:key=path.relative_to(root).as_posix()
        except ValueError:key=str(path)
        token=tracked.get(key) if key not in dirty else None
        result[str(path)]=( "git:"+token if token else "sha256:"+hashlib.sha256(path.read_bytes()).hexdigest())
    return result

class ParentIndex:
    def __init__(self, db, years):
        self.db=db
        db.executescript("""
        CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT);
        CREATE TABLE IF NOT EXISTS reports(path TEXT PRIMARY KEY,token TEXT);
        CREATE TABLE IF NOT EXISTS events(path TEXT,id TEXT,payload TEXT,PRIMARY KEY(path,id));
        CREATE INDEX IF NOT EXISTS events_by_id ON events(id,path);
        CREATE TABLE IF NOT EXISTS best(id TEXT PRIMARY KEY,score REAL,category TEXT,payload TEXT);
        CREATE INDEX IF NOT EXISTS best_rank ON best(score DESC,id,category);
        """)
        scope=encode([VERSION,list(years)])
        old=db.execute("SELECT value FROM meta WHERE key='scope'").fetchone()
        if not old or old[0]!=scope:
            with db:
                for name in ("reports","events","best"):db.execute("DELETE FROM "+name)
                db.execute("INSERT OR REPLACE INTO meta VALUES('scope',?)",(scope,))

    def replay(self, key, winner=None, exploration=None):
        events=(event for (payload,) in self.db.execute("SELECT payload FROM events WHERE id=? ORDER BY path",(key,)) for event in json.loads(payload))
        return reduce_events(events,winner,exploration)

    def sync(self, tokens, read_events):
        db=self.db
        old=dict(db.execute("SELECT path,token FROM reports"))
        changed=sorted(p for p,t in tokens.items() if old.get(p)!=t)
        removed=sorted(set(old)-set(tokens))
        dirty=set()
        with db:
            for path in removed+changed:
                dirty.update(k for (k,) in db.execute("SELECT id FROM events WHERE path=?",(path,)))
                db.execute("DELETE FROM events WHERE path=?",(path,))
                db.execute("DELETE FROM reports WHERE path=?",(path,))
            for path in changed:
                entries=read_events(path)
                dirty.update(entries)
                db.executemany("INSERT INTO events VALUES(?,?,?)",((path,k,encode(v)) for k,v in entries.items()))
                db.execute("INSERT INTO reports VALUES(?,?)",(path,tokens[path]))
            for key in sorted(dirty):
                winner,exploration=self.replay(key)
                if winner:
                    db.execute("INSERT OR REPLACE INTO best VALUES(?,?,?,?)",(key,winner["score"],winner.get("category"),encode([winner,exploration])))
                else:db.execute("DELETE FROM best WHERE id=?",(key,))
        return {"newOrChanged":len(changed),"removed":len(removed),"affected":len(dirty),"reports":len(tokens)}

    def candidates(self, saved_entries, saved_exploration, spec_id):
        # Previous selected parents were historically retained before replaying
        # reports. Replay only those IDs (including saved exploration winners)
        # so equal-score replacement and sensitivity evidence stay identical.
        initial={};explore={}
        for category,entries in saved_entries.items():
            for entry in entries:
                item=normalize(category,entry,spec_id)
                if item:
                    k=item["id"];initial[k]=retain(initial.get(k),item)
                    explore[k]=better_exploration(explore.get(k),item)
        for entry in saved_exploration.values():
            if entry:
                k=entry["id"]
                # The old loop seeds the historical winner before retaining
                # saved pool members, so merge in that same order.
                explore[k]=better_exploration(better_exploration(None,entry),explore.get(k))
        overrides=set(initial)|set(explore)
        exceptional=[];best_exploration=dict.fromkeys(PARENT_POOLS)
        def add_explore(e):
            if e:
                family=family_of(e)
                best_exploration[family]=better_exploration(best_exploration[family],e)
        for k in sorted(overrides):
            w,e=self.replay(k,initial.get(k),explore.get(k))
            if w:exceptional.append(w)
            add_explore(e)
        def ordinary():
            for key,payload in self.db.execute("SELECT id,payload FROM best ORDER BY score DESC,id,category"):
                if key in overrides:continue
                w,e=json.loads(payload)
                add_explore(e)
                yield w
        order=lambda e:(-e["score"],e["id"],e.get("category") or "")
        pools={k:[] for k in PARENT_POOLS}
        for item in heapq.merge(ordinary(),sorted(exceptional,key=order),key=order):
            pools[family_of(item)].append(item)
        return pools,best_exploration

def collect(root, paths, years, default_years, load, spec_id, saved_entries, saved_exploration):
    root=Path(root)
    directory=root/".ci-parent-index"
    directory.mkdir(parents=True,exist_ok=True)
    path=directory/"parents.sqlite3"
    # Stable relative paths survive changing runner/worktree locations.
    absolute=report_tokens(root,paths)
    lookup={}
    for name,token in absolute.items():
        p=Path(name)
        try:key=p.relative_to(root).as_posix()
        except ValueError:key=name
        lookup[key]=(p,token)
    tokens={k:t for k,(_,t) in lookup.items()}
    def run():
        with closing(sqlite3.connect(path)) as db:
            index=ParentIndex(db,years)
            stats=index.sync(tokens,lambda k:report_events(load(lookup[k][0],{}) or {},years,spec_id,default_years))
            result=index.candidates(saved_entries,saved_exploration,spec_id)
            print("PARENT INDEX",encode(stats),flush=True)
            return result
    try:return run()
    except sqlite3.DatabaseError:
        # A failed/corrupt cache is disposable, never a research checkpoint.
        path.unlink(missing_ok=True)
        return run()
