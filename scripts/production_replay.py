#!/usr/bin/env python3
"""Replay the adopted theory for public display; canonical predictions are immutable."""
from __future__ import annotations
import argparse, hashlib, json, re, subprocess
from copy import deepcopy
from pathlib import Path
from core.json_io import read_json, write_json
from core.schema_versions import PRODUCTION_REPLAY_VERSION
from core.prediction_fingerprint import PredictionFingerprint
import settlement_rules as settlement

ROOT=Path(__file__).resolve().parents[1]
CACHE=ROOT/"data/history_cache/production_replay"
CONFIG=ROOT/"data/history_cache/continuous_lab/promotion/production.json"
MANIFEST=CACHE/"manifest.json"
R0="unified-d3-main-v1"
VERSION=PRODUCTION_REPLAY_VERSION

def load(p,default=None):
    return read_json(p,default)

def write(p,data):
    write_json(p,data,max_bytes=90*1024*1024)

def groups():
    index=load(ROOT/"data/history_years/index.json",{"years":[]})
    out={}
    for e in index["years"]:
        y=str(e["year"]);names=e["files"]
        if y in out or not re.fullmatch(r"\d{4}",y) or not names or len(set(names))!=len(names) or any(not re.fullmatch(y+r"-\d{2}\.json",n) for n in names):
            raise ValueError("Invalid archive group")
        out[y]=[ROOT/"data/history_years"/n for n in names]
    out["live"]=[ROOT/"data/races.json"]
    return out

def signatures(source):
    out={}
    for key,paths in source.items():
        h=hashlib.sha256()
        for p in paths:
            h.update(str(p.relative_to(ROOT)).encode())
            with p.open("rb") as f:
                while chunk:=f.read(1024*1024):h.update(chunk)
        out[key]=h.hexdigest()
    return out

def events():
    return load(CONFIG,{"events":[]})["events"]

def replay_signatures(source,event,raw_commit=None):
    base=signatures(source)
    family=(event.get("spec") or {}).get("family")
    if family not in ("expanded","renewal"):return base
    # Every group depends on prior years and the raw history. Invalidate all
    # groups together on a correction, rather than mix different models.
    import subprocess
    raw_commit=raw_commit or subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip()
    raw_tree=subprocess.check_output(["git","ls-tree",raw_commit,"--","data/history_cache/raw_racing/days","data/history_cache/research_extension"],cwd=ROOT)
    raw_digest=hashlib.sha256(raw_tree).hexdigest()
    if family=="renewal":
        from core.index_score_cache import raw_snapshot_identity
        raw_digest=raw_snapshot_identity(ROOT,raw_commit,include_grades=True)
    identity=prediction_digest({"groups":base,"raw":raw_digest,"event":event["eventId"]})
    return {key:prediction_digest([identity,key,value]) for key,value in base.items()}

def needed():
    es=events()
    if not es:return False
    m=load(MANIFEST,{})
    return (m.get("version")!=VERSION or m.get("eventId")!=es[-1]["eventId"] or
            m.get("signatures")!=replay_signatures(groups(),es[-1]) or not m.get("predictionDigests") or not m.get("snapshotId") or
            (bool(es[-1].get("spec")) and not m.get("researchVerification")))

def excluded(r):
    return r.get("predictionDisabled") is True or "新馬" in str(r.get("raceName","")) or r.get("predictionDisabledReason")=="新馬戦"

def baseline(r):
    return (r.get("modelMeta") or {}).get("labProduction",{}).get("originalPrediction") or r["prediction"]

def replay(days,event):
    import continuous_lab as lab
    from promotion_gate import predict
    out={};year=None;spec=event.get("spec")
    for d in sorted(days,key=lambda d:d["date"]):
        day=d["date"]
        if day[:4]!=year:
            year=day[:4];training=[];count=0;last_fit=-12;complete_days=0
            model=lab.Model([spec["family"]]) if spec else None
        complete=lab.complete_day(d)
        if spec and count>=lab.MIN_TRAIN and complete_days-last_fit>=12:
            assert all(row["date"]<day for row in training)
            model=lab.Model([spec["family"]]).fit(training);last_fit=complete_days
        pending=[]
        for r in d["races"]:
            if excluded(r):continue
            rid=r["raceId"]
            if rid in out:raise ValueError(f"Duplicate race {rid}")
            p=predict(model,day,r,spec) if spec else deepcopy(baseline(r))
            settlement.main_horse(p);out[rid]=p
            if spec and complete:pending.extend(lab.features(day,r,True))
        if complete:
            training.extend(pending);count+=len({row["race_id"] for row in pending});complete_days+=1
    return out

def label(event,es):
    if event["id"]==R0:return "R0"
    previous=next((x for x in reversed(es) if x["id"]==event["id"] and x["event"]=="promote"),event)
    n=previous.get("reason",{}).get("round")
    if isinstance(n,int):
        plan=load(ROOT/"data/history_cache/continuous_lab/rounds"/str(n)/"plan.json",{})
        for i,k in enumerate(plan.get("specs",{}),1):
            if k==event["id"]:return f"R{n}-{i:02d}"
    return event["id"]

def prediction_digest(picks):
    return hashlib.sha256(json.dumps(picks,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()

def verify_research_totals(days,picks,expected):
    """Exact integer stakes, returns, hits and race counts on frozen inputs."""
    import logic_lab as old
    actual=old.bucket()
    for day in days:
        for race in day["races"]:
            if excluded(race):continue
            old.add(actual,picks[race["raceId"]],race["result"])
    for key,value in actual.items():
        if expected.get(key)!=value:
            raise ValueError(f"Research/replay mismatch: {key}: {value} != {expected.get(key)}")
    return actual

def verify_prediction_fingerprint(days,picks,expected):
    fingerprint=PredictionFingerprint()
    for day in sorted(days,key=lambda d:d["date"]):
        for race in day["races"]:
            if not excluded(race):
                fingerprint.add(day["date"],race["raceId"],picks[race["raceId"]])
    if fingerprint.value()!=expected:
        raise ValueError("Research/replay per-race prediction fingerprint mismatch")
    return fingerprint.value()


def research_store():
    return ROOT/"data/history_cache/continuous_lab"


def verify_adoption(event,source_events):
    """Check frozen research inputs before building any new public projection."""
    if not event.get("spec"):return None
    from promotion_gate import digest
    import continuous_lab as lab
    origin=next((e for e in reversed(source_events) if e["id"]==event["id"] and e["event"]=="promote"),None)
    if not origin:raise ValueError("Missing adoption origin")
    reason=origin.get("reason",{})
    number=reason.get("round");commit=reason.get("sourceCommit")
    if not isinstance(number,int) or not re.fullmatch(r"[a-f0-9]{40}",str(commit)):
        raise ValueError("Missing frozen research source")
    reports=research_store()
    report=load(reports/"rounds"/str(number)/"report.json")
    if report is None:
        # Early rounds used epoch directories.
        report=load(reports/"epochs"/str((number-1)//lab.LEGACY_ROUNDS+1)/str((number-1)%lab.LEGACY_ROUNDS)/"report.json")
    if not report or report.get("sourceCommit")!=commit:raise ValueError("Adoption research report mismatch")
    candidate=next((r for r in report["ranked"] if r["id"]==event["id"]),None)
    if not candidate or candidate["spec"]!=event["spec"]:raise ValueError("Adoption specification mismatch")
    fingerprints=candidate.get("predictionFingerprints",{})
    if report.get("researchManifest",{}).get("version",1)>=2 and set(fingerprints)!=set(candidate["yearly"]):
        raise ValueError("Missing frozen per-race prediction evidence")
    identity={"source":commit,"report":candidate["yearly"],"spec":event["spec"],"code":event.get("codeDigest") or digest(),"predictionFingerprints":fingerprints}
    family=event["spec"].get("family")
    renewal=family=="renewal"
    expanded=family in ("expanded","renewal")
    if renewal and not event.get("runtimeManifest"):raise ValueError("Missing frozen renewal runtime")
    years=sorted(map(int,candidate["yearly"]))
    if expanded:
        raw_commit=report.get("rawCommit")
        if not re.fullmatch(r"[a-f0-9]{40}",str(raw_commit)):
            raise ValueError("Missing frozen raw racing source")
        identity["rawCommit"]=raw_commit
        identity["indexReplayContract"]="renewal-period-v1" if renewal else "continuous-period-v1"
    key=prediction_digest(identity)
    path=CACHE/event["eventId"]/"research-verification.json"
    saved=load(path,{})
    # The cached evidence must contain exact integer settlement fields and
    # every expected prediction fingerprint, not merely the correct key.
    import logic_lab as old
    expected_totals={y:{k:v[k] for k in old.bucket()} for y,v in candidate["yearly"].items()}
    if (saved.get("identity")==key and saved.get("years")==expected_totals
            and saved.get("predictionFingerprints")==fingerprints
            and saved.get("sourceCommit")==commit and saved.get("round")==number
            and (not expanded or saved.get("rawCommit")==raw_commit)):
        return saved
    totals={};verified={}
    annual=None;full_picks=None
    if expanded:
        # Index models carry learning history across year boundaries. Replaying
        # each year independently would change both predictions and payouts.
        from core.adopted_runtime import replay as adopted_replay
        annual={year:lab.read_year(commit,year) for year in years}
        full_days={}
        for year in years:
            for day in annual[year]:
                if day["date"] in full_days:raise ValueError("Duplicate frozen research date")
                full_days[day["date"]]=day["races"]
        # Old synthetic/archived trials need no event runtime; real adoptions
        # carry the exact manifest and use the common adopted-code dispatcher.
        if event.get("runtimeManifest"):
            full_picks=adopted_replay(ROOT,event,[{"date":d,"races":r} for d,r in full_days.items()],raw_commit=raw_commit)
        else:
            from core.frozen_raw_days import reader
            from index_shadow import replay_completed
            full_picks=replay_completed(event["spec"],full_days,reader(ROOT,raw_commit))
    for year in years:
        days=annual[year] if expanded else lab.read_year(commit,year)
        if expanded:picks=full_picks
        elif event.get("runtimeManifest"):
            from core.adopted_runtime import replay as adopted_replay
            picks=adopted_replay(ROOT,event,days)
        else:picks=replay(days,event)
        totals[str(year)]=verify_research_totals(days,picks,candidate["yearly"][str(year)])
        if str(year) in fingerprints:
            verified[str(year)]=verify_prediction_fingerprint(days,picks,fingerprints[str(year)])
    evidence={"identity":key,"sourceCommit":commit,"round":number,"years":totals,"predictionFingerprints":verified}
    if expanded:evidence["rawCommit"]=raw_commit
    write(path,evidence)
    return evidence

def read_verified_group(path,signature,expected):
    """Treat corrupt or incomplete checkpoints as a cache miss."""
    try:
        saved=load(path,{})
        picks=saved.get("predictions")
        if (saved.get("version")==VERSION and saved.get("signature")==signature
                and isinstance(picks,dict) and set(picks)==expected
                and saved.get("predictionDigest")==prediction_digest(picks)):
            return picks
    except (ValueError,TypeError,AttributeError,OSError):
        pass
    return None

def snapshot_group_path(eid,key,signature,digest):
    if not re.fullmatch(r"[a-f0-9]{16}",eid) or not re.fullmatch(r"(?:live|\d{4})",key):
        raise ValueError("Invalid snapshot group")
    if any(not re.fullmatch(r"[a-f0-9]{64}",v) for v in (signature,digest)):
        raise ValueError("Invalid snapshot digest")
    return CACHE/"snapshots"/eid/(key+"-"+signature+"-"+digest+".json")

def archive_manifest(manifest):
    """Keep a content-addressed record of every completed replay snapshot."""
    identity=prediction_digest(manifest)
    archived={**manifest,"snapshotId":identity}
    path=CACHE/"manifests"/(identity+".json")
    if path.exists() and load(path)!=archived:raise ValueError("Immutable manifest mismatch")
    if not path.exists():write(path,archived)
    return archived

def load_snapshot(identity):
    if not re.fullmatch(r"[a-f0-9]{64}",identity):raise ValueError("Invalid snapshot ID")
    m=load(CACHE/"manifests"/(identity+".json"))
    if not m or m.get("snapshotId")!=identity or prediction_digest({k:v for k,v in m.items() if k!="snapshotId"})!=identity:
        raise ValueError("Missing or corrupt archived manifest")
    return m

def group_for_manifest(m,key):
    if m.get("snapshotId"):
        return snapshot_group_path(m["eventId"],key,m["signatures"][key],m["predictionDigests"][key])
    return CACHE/m["eventId"]/(key+".json")

def prepare(source_events=None,*,activate=True):
    es=events() if source_events is None else source_events
    if not es:return
    event=es[-1];eid=event["eventId"]
    if not re.fullmatch(r"[a-f0-9]{16}",eid):raise ValueError("Invalid event ID")
    if event.get("spec"):
        from core.adopted_runtime import current
        if not current(event) and not event.get("runtimeManifest"):
            raise ValueError("No restorable production inference for event")
    evidence=verify_adoption(event,es)
    source=groups()
    expanded=(event.get("spec") or {}).get("family") in ("expanded","renewal")
    raw_commit=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip() if expanded else None
    sigs=replay_signatures(source,event,raw_commit);seen=set();digests={}
    previous=load(MANIFEST,{})
    full_picks=None
    for key,paths in source.items():
        p=CACHE/eid/(key+".json")
        days=[d for path in paths for d in load(path)["days"]]
        expected={r["raceId"] for d in days for r in d["races"] if not excluded(r)}
        picks=None
        if previous.get("eventId")==eid and previous.get("signatures",{}).get(key)==sigs[key] and previous.get("predictionDigests",{}).get(key):
            picks=read_verified_group(group_for_manifest(previous,key),sigs[key],expected)
        if picks is None:picks=read_verified_group(p,sigs[key],expected)
        if picks is None:
            from core.adopted_runtime import replay as adopted_replay
            if expanded:
                if full_picks is None:
                    import continuous_lab as lab
                    all_days=[d for files in source.values() for file in files for d in load(file)["days"]]
                    # Extra research years precede the public archive.
                    first=min(int(d["date"][:4]) for d in all_days)
                    for year in sorted(map(int,evidence["years"])):
                        if year<first:all_days.extend(lab.read_year(raw_commit,year))
                    full_picks=adopted_replay(ROOT,event,sorted(all_days,key=lambda d:d["date"]),raw_commit=raw_commit)
                picks={rid:full_picks[rid] for rid in expected}
            else:picks=adopted_replay(ROOT,event,days) if event.get("runtimeManifest") else replay(days,event)
            if set(picks)!=expected:raise ValueError("Incomplete replay")
        if seen.intersection(picks):raise ValueError("Duplicate race across groups")
        digests[key]=prediction_digest(picks)
        snapshot=snapshot_group_path(eid,key,sigs[key],digests[key])
        if read_verified_group(snapshot,sigs[key],expected) is None:
            write(snapshot,{"version":VERSION,"signature":sigs[key],"predictions":picks,
                            "predictionDigest":digests[key]})
        seen.update(picks);print("REPLAY READY",key,len(picks),flush=True)
    manifest={"version":VERSION,"eventId":eid,"id":event["id"],"theoryNumber":label(event,es),"signatures":sigs,"predictionDigests":digests}
    if evidence:manifest["researchVerification"]=evidence["identity"]
    manifest["sourceCommit"]=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip()
    if replay_signatures(source,event)!=sigs:raise RuntimeError("Replay inputs changed during computation")
    archived=archive_manifest(manifest)
    if activate:write(MANIFEST,archived)
    return archived

def prepare_index_trial(event, source, raw_commit, destination, *, training_prefix=()):
    """Build an index projection in a new external directory only.

    All groups use one chronological training stream, including any research
    extension preceding the public archive. The actual adoption gate and
    production manifest are intentionally untouched.
    """
    from core.frozen_raw_days import reader
    from index_shadow import replay_projection
    from promotion_gate import digest,verify_runtime_manifest
    if event.get("spec",{}).get("family")!="expanded":
        raise ValueError("Index trial requires an expanded theory")
    if event.get("codeDigest")!=digest() or not event.get("runtimeManifest"):
        raise ValueError("Missing verified index runtime")
    verify_runtime_manifest(event["runtimeManifest"])
    root=ROOT.resolve()
    destination=Path(destination).resolve()
    if destination.exists() or destination==root or root in destination.parents:
        raise ValueError("Trial destination must be a new external directory")
    before=signatures(source)
    groups_days={key:[d for path in paths for d in load(path)["days"]] for key,paths in source.items()}
    days=[*training_prefix,*[d for group in groups_days.values() for d in group]]
    picks=replay_projection(event["spec"],days,reader(root,raw_commit))
    required={r["raceId"] for group in groups_days.values() for d in group for r in d["races"] if not excluded(r)}
    prefix_ids={r["raceId"] for d in training_prefix for r in d["races"] if not excluded(r)}
    if prefix_ids & required or set(picks)!=required|prefix_ids:
        raise ValueError("Trial projection coverage mismatch")
    if signatures(source)!=before:
        raise ValueError("Trial source changed during reconstruction")
    from tempfile import TemporaryDirectory
    import shutil
    destination.parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=destination.parent,prefix=".index-projection-") as temp:
        stage=Path(temp)/"projection";stage.mkdir()
        m={"id":event["id"],"eventId":event["eventId"],"theoryNumber":"trial-only"}
        output_digests={}
        for key,paths in source.items():
            group_picks={}
            for path in paths:
                data=load(path)
                for d in data["days"]:
                    for race in d["races"]:
                        if excluded(race):continue
                        rid=race["raceId"]
                        if rid in group_picks:raise ValueError("Duplicate trial race")
                        apply_prediction(race,picks[rid],m)
                        group_picks[rid]=picks[rid]
                write(stage/path.relative_to(root),data)
            output_digests[key]=prediction_digest(group_picks)
        result={"version":1,"trialOnly":True,"id":event["id"],"rawCommit":raw_commit,
                "sourceSignatures":before,"predictionDigests":output_digests,"races":len(required)}
        write(stage/"trial-manifest.json",result)
        if signatures(source)!=before:raise ValueError("Trial source changed during projection")
        stage.rename(destination)
    return result


def apply_prediction(r,p,m):
    settlement.main_horse(p)
    meta=r.setdefault("modelMeta",{});detail=meta.get("indexDetail")
    if detail and detail.get("horses"):
        allowed={int(h["no"]) for h in detail["horses"]}
        if not set(map(int,p["axes"]+p["opponents"]))<=allowed:raise ValueError("Invalid replay horse")
    r["prediction"]=deepcopy(p);r["danger"]=list(p.get("excluded") or [])
    if detail:detail["prediction"]=deepcopy(p)
    meta["labReplay"]={k:m[k] for k in ("id","eventId","theoryNumber")}
    meta["labReplay"]["reconstructed"]=bool(r.get("result"))
    meta["singleWin"]=settlement.single_metadata(p)
    meta["singleWin"]["modelMode"]="reconstructed-theory"
    settlement.normalize(r)
    if r.get("result"):r["historicalReconstruction"]=True

def aggregate(days):
    hits=n=finished=win=tri=ws=ts=0
    for d in days:
        for r in d["races"]:
            if excluded(r):continue
            n+=1
            if not r.get("result"):continue
            finished+=1;win+=r["winReturn"];tri+=r["payout"];ws+=r["winStake"];ts+=r["stake"]
            hits+=int(r["winReturn"]>0 or r["payout"]>0)
    return ({"hits":hits,"predictedCount":n,"finishedCount":finished,
             "winRecovery":100*win/ws if ws else 0,"triRecovery":100*tri/ts if ts else 0},
            {"winStake":ws,"winReturn":win,"triStake":ts,"triReturn":tri})

def publish(output):
    es=events()
    if not es:return
    source=groups();m=load(MANIFEST)
    if m:
        if m.get("snapshotId") and load_snapshot(m["snapshotId"])!=m:raise ValueError("Active manifest does not match archive")
        if m.get("version")!=VERSION or m["eventId"] not in {e["eventId"] for e in es}:raise ValueError("Invalid replay manifest")
        registered=next(e for e in es if e["eventId"]==m["eventId"])
        if m["signatures"]!=replay_signatures(source,registered):raise RuntimeError("Stale replay; retain previous complete deployment")
        if registered["id"]!=m["id"]:raise ValueError("Replay event/theory mismatch")
        if registered.get("spec") and not m.get("researchVerification"):raise ValueError("Research verification missing")
    else:
        m={"id":R0,"eventId":"initial","theoryNumber":"R0"}
    # Numbering is presentation metadata; the immutable replay manifest stays unchanged.
    from build_lab_dashboard import public_theory_label
    m={**m,"theoryNumber":public_theory_label(m["theoryNumber"])}
    index=load(output/"data/history_years/index.json",{"years":[]})
    entries={str(e["year"]):e for e in index["years"]}
    for key,paths in source.items():
        picks=None
        if m["eventId"]!="initial":
            saved=load(group_for_manifest(m,key),{})
            if saved.get("signature")!=m["signatures"][key]:raise ValueError("Replay group mismatch")
            picks=saved["predictions"]
            if m.get("predictionDigests",{}).get(key)!=prediction_digest(picks):
                raise ValueError("Replay prediction digest mismatch")
        seen=set();days=[]
        for path in paths:
            dest=output/path.relative_to(ROOT);data=load(dest)
            for day in data["days"]:
                for r in day["races"]:
                    if excluded(r):continue
                    rid=r["raceId"]
                    if rid in seen:raise ValueError("Duplicate public race")
                    seen.add(rid)
                    apply_prediction(r,picks[rid] if picks is not None else baseline(r),m)
            days.extend(data["days"])
            data["productionReplay"]={k:m[k] for k in ("id","eventId","theoryNumber")}
            data["productionReplay"]["pending"]=m["eventId"]!=es[-1]["eventId"]
            write(dest,data)
        if picks is not None and set(picks)!=seen:raise ValueError("Public coverage mismatch")
        if key!="live":
            e=entries[key];e["summary"],e["totals"]=aggregate(days)
            if len(days)!=e["dateCount"] or sum(len(d["races"]) for d in days)!=e["raceCount"]:raise ValueError("Archive coverage changed")
            e["version"]=str(e["version"])+"-"+m["eventId"];e["mainSelection"]=m["id"];e["reconstructed"]=True
    write(output/"data/history_years/index.json",index)
    print("PUBLIC REPLAY",m["theoryNumber"],flush=True)

def main():
    p=argparse.ArgumentParser();g=p.add_mutually_exclusive_group(required=True)
    g.add_argument("--needed",action="store_true");g.add_argument("--prepare",action="store_true");g.add_argument("--publish",type=Path)
    g.add_argument("--snapshot",help="Inspect an immutable replay manifest by ID")
    a=p.parse_args()
    if a.needed:print("true" if needed() else "false")
    elif a.prepare:prepare()
    elif a.snapshot:print(json.dumps(load_snapshot(a.snapshot),ensure_ascii=False,indent=2))
    else:publish(a.publish)

if __name__=="__main__":main()
