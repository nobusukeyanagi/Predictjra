#!/usr/bin/env python3
"""One-time, stopped-boundary migration from internal 304 to public 196.

Run only on an isolated CI checkout. The caller publishes a single commit
after verifying all public results, replay evidence and maintenance guards.
"""
import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
STORE=ROOT/"data/history_cache/continuous_lab"
REPLAY=ROOT/"data/history_cache/production_replay"
OFFSET=108
LAST=195
NEXT=196

def read(path):
    return json.loads(path.read_text(encoding="utf-8"))

def write(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,ensure_ascii=False,allow_nan=False,indent=2)+"\n",encoding="utf-8")

def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()

def number(n):
    if type(n) is not int or not OFFSET<n<=NEXT+OFFSET:
        raise ValueError(f"Unexpected retained round reference: {n!r}")
    return n-OFFSET

def migrate_value(value):
    if isinstance(value,list):
        return [migrate_value(v) for v in value]
    if isinstance(value,dict):
        out={}
        for key,v in value.items():
            if key in ("round","pauseAfterRound") and type(v) is int:
                out[key]=number(v)
            elif key=="theoryNumber" and isinstance(v,str) and re.fullmatch(r"R\d+-\d+",v):
                m=re.fullmatch(r"R(\d+)-(\d+)",v)
                out[key]=f"R{number(int(m[1]))}-{m[2]}"
            elif key=="legacyPath":
                raise ValueError("Retained record depends on deleted epoch")
            else:
                out[key]=migrate_value(v)
        return out
    if isinstance(value,str):
        m=re.fullmatch(r"(data/history_cache/continuous_lab/rounds/)(\d+)(/.*)",value)
        if m:
            return m[1]+str(number(int(m[2])))+m[3]
    return value

def convert_file(path):
    old=read(path)
    new=migrate_value(old)
    if new!=old:
        write(path,new)
    return new

def edit(path,old,new):
    p=ROOT/path
    s=p.read_text(encoding="utf-8")
    if s.count(old)!=1:
        raise ValueError(f"Source patch mismatch {path}: {old[:100]!r}")
    p.write_text(s.replace(old,new,1),encoding="utf-8")

def source_changes():
    p="scripts/core/policy.py"
    edit(p,"NINE_PARENT_START = 292  # Public R184","NINE_PARENT_START = 184")
    edit(p,"SPLIT_INDEX_EVOLUTION_START = 297  # Public R189","SPLIT_INDEX_EVOLUTION_START = 189")
    edit(p,"PAIRED_INDEX_START = 300  # Public R192","PAIRED_INDEX_START = 192")
    p="scripts/build_lab_dashboard.py"
    edit(p,"PUBLIC_ROUND_START=109\n","")
    edit(p,'''    """Public numbering only; never use to locate a frozen research record."""
    return number-PUBLIC_ROUND_START+1 if type(number) is int and number>=PUBLIC_ROUND_START else None''',
         '''    """Canonical round number (identical to the public number)."""
    return number if type(number) is int and number>=1 else None''')
    p="scripts/continuous_lab.py"
    edit(p,'range(max(109,s["round"]-8),s["round"])','range(max(1,s["round"]-8),s["round"])')
    edit(p,'(head() if s["round"]>=109 else None)','head()')
    edit(p,'''    if s["round"]>=109:
        from integrated_research import add_candidates
        add_candidates(result,s,raw_commit,load,parents=pools,seen=seen,effective_seen=index_effective)
        assert len(result["specs"])==sum(result["categoryCounts"].values())
        assert all(list(categories.values()).count(k)==v for k,v in result["categoryCounts"].items())''',
         '''    from integrated_research import add_candidates
    add_candidates(result,s,raw_commit,load,parents=pools,seen=seen,effective_seen=index_effective)
    assert len(result["specs"])==sum(result["categoryCounts"].values())
    assert all(list(categories.values()).count(k)==v for k,v in result["categoryCounts"].items())''')
    # Obsolete epoch checkpoints are removed. Keep historical frozen code in Git,
    # but current runtime should never discover the deleted plans or reports.
    edit(p,'list((STORE/"epochs").glob("*/*/plan.json"))+list((STORE/"rounds").glob("*/plan.json"))','list((STORE/"rounds").glob("*/plan.json"))')
    edit(p,'list((STORE/"rounds").glob("*/report.json"))+list((STORE/"epochs").glob("*/*/report.json"))','list((STORE/"rounds").glob("*/report.json"))')
    p="scripts/build_lab_dashboard.py"
    edit(p,'''    paths=[((int(p.parent.name)-1)*LEGACY_ROUNDS+int(p.name)+1,p)
           for p in (STORE/"epochs").glob("*/*") if p.is_dir() and p.name.isdigit() and p.parent.name.isdigit()]
    paths.extend((int(p.name),p) for p in (STORE/"rounds").glob("*") if p.is_dir() and p.name.isdigit())''',
         '''    paths=[(int(p.name),p) for p in (STORE/"rounds").glob("*") if p.is_dir() and p.name.isdigit()]''')
    p="scripts/test_public_rounds.py"
    edit(p,'"""Public numbering is independent of immutable plans and evaluation totals."""','"""Canonical round numbering and unchanged evaluation totals."""')
    edit(p,"assert public_round(108) is None","assert public_round(0) is None")
    edit(p,"assert public_round(109)==1 and public_round(110)==2 and public_round(179)==71","assert public_round(1)==1 and public_round(2)==2 and public_round(196)==196")
    edit(p,'assert public_theory_label("R109-85")=="R1-85"','assert public_theory_label("R1-85")=="R1-85"')
    edit(p,'assert public_theory_label("R179-96")=="R71-96"','assert public_theory_label("R71-96")=="R71-96"')
    edit(p,'theory_numbers(109,','theory_numbers(1,')
    edit(p,'str(item["round"]+108)','str(item["round"])')
    p="scripts/test_integrated_research.py"
    edit(p,"assert SPLIT_INDEX_EVOLUTION_START == 297","assert SPLIT_INDEX_EVOLUTION_START == 189")
    # The old fixture covered epoch handoff; its generation now uses the full
    # research policy at every canonical round. Frozen epoch compatibility
    # itself is still tested, while the old 48-theory-only assertion is retired.
    p="scripts/test_continuous_lab.py"
    edit(p,'assert len(first["specs"])==48 and lab.plan(next_state)==first','assert len(first["specs"])==96 and lab.plan(next_state)==first')
    # Rebuild parent index from retained reports, not deleted cached parents.
    p="scripts/core/parent_index.py"
    edit(p,"VERSION = 1","VERSION = 2")

def migrate():
    state=read(STORE/"state.json")
    hold=read(ROOT/"scripts/research_maintenance.json")
    if state["round"]==NEXT and hold["pauseAfterRound"]==LAST:
        print("ALREADY MIGRATED",flush=True)
        return
    if state["round"]!=NEXT+OFFSET or hold["pauseAfterRound"]!=LAST+OFFSET:
        raise ValueError("Not the approved stopped R195 boundary")
    if (STORE/"rounds"/str(NEXT+OFFSET)).exists():
        raise ValueError("R196 plan already exists")
    latest=read(STORE/"latest.json")
    if latest["round"]!=LAST+OFFSET:
        raise ValueError("Unexpected latest completed round")
    decision=read(STORE/"promotion/decisions"/f"{LAST+OFFSET}.json")
    if decision.get("status") in (None,"pending","comparison_pending","implementation_pending"):
        raise ValueError("Latest decision incomplete")
    # A full public projection is the before/after contract, not just counters.
    import build_lab_dashboard
    before=build_lab_dashboard.build()
    assert before["round"]==NEXT and before["completedRounds"]==LAST
    assert before["maintenance"]=={"paused":True,"pauseAfterRound":LAST}
    assert [h["round"] for h in before["history"]]==list(range(1,NEXT))
    # Temporary directories prevent name collisions (e.g. old R109/new R109).
    old=STORE/"rounds"
    temp=STORE/"rounds-renumbered"
    temp.mkdir()
    retained=[]
    for n in range(OFFSET+1,LAST+OFFSET+1):
        folder=old/str(n)
        plan=read(folder/"plan.json");report=read(folder/"report.json")
        assert plan["round"]==report["round"]==n
        assert plan["sourceCommit"]==report["sourceCommit"]
        before_ids=list(plan["specs"])
        newpath=temp/str(number(n))
        shutil.move(folder,newpath)
        for path in newpath.rglob("*.json"):
            convert_file(path)
        p=read(newpath/"plan.json")
        r=read(newpath/"report.json")
        assert list(p["specs"])==before_ids and p["specs"]==plan["specs"]
        assert r["ranked"]==report["ranked"] and r["champion"]==report["champion"]
        manifest=p.get("researchManifest",{})
        if "controlEventsFingerprint" in manifest:
            # Only round metadata inside the copied adoption event changed.
            manifest["controlEventsFingerprint"]=digest(p.get("controlEvents",{}))
            write(newpath/"plan.json",p)
            if "researchManifest" in r:
                r["researchManifest"]["controlEventsFingerprint"]=manifest["controlEventsFingerprint"]
                write(newpath/"report.json",r)
        retained.append(number(n))
    shutil.rmtree(old)
    temp.rename(old)
    assert retained==list(range(1,NEXT))
    shutil.rmtree(STORE/"epochs",ignore_errors=True)
    # Remove old trial records that point to retired rounds, not valid trials.
    trials=STORE/"promotion/trials"
    for d in sorted(trials.iterdir()) if trials.exists() else []:
        p=d/"trial.json"
        if p.is_file() and type(read(p).get("round")) is int and read(p)["round"]<=OFFSET:
            shutil.rmtree(d)
    shutil.rmtree(STORE/"shadow",ignore_errors=True)
    decisions=STORE/"promotion/decisions"
    temp=STORE/"promotion/decisions-renumbered";temp.mkdir()
    for p in sorted(decisions.glob("*.json")):
        n=int(p.stem)
        if n<=OFFSET:
            continue
        v=migrate_value(read(p))
        assert v["round"]==number(n)
        write(temp/f"{number(n)}.json",v)
    shutil.rmtree(decisions);temp.rename(decisions)
    for p in (STORE/"state.json",STORE/"promotion/summary.json",STORE/"promotion/production.json"):
        convert_file(p)
    write(STORE/"latest.json",read(old/str(LAST)/"report.json"))
    for p in trials.rglob("*.json") if trials.exists() else []:
        convert_file(p)
    # The saved elite pool is merely a rebuildable selection cache. Keeping
    # entries from deleted trials would resurrect them after the migration.
    (STORE/"elite_pools.json").unlink(missing_ok=True)
    write(ROOT/"scripts/research_maintenance.json",{"pauseAfterRound":LAST})
    # Prediction snapshots are content-addressed. Rename their manifest
    # identities if and only if all references are confined to this cache.
    manifest_dir=REPLAY/"manifests"
    active=read(REPLAY/"manifest.json")
    archives={p.stem:read(p) for p in manifest_dir.glob("*.json")}
    assert archives[active["snapshotId"]]==active
    remap={}
    new_archives={}
    for ident,m in archives.items():
        assert m["snapshotId"]==ident and digest({k:v for k,v in m.items() if k!="snapshotId"})==ident
        new=migrate_value({k:v for k,v in m.items() if k!="snapshotId"})
        new_id=digest(new)
        new_archives[new_id]={**new,"snapshotId":new_id}
        remap[ident]=new_id
        assert m["predictionDigests"]==new["predictionDigests"] and m["eventId"]==new["eventId"]
        if ident!=new_id:
            # Reject unexamined live pointers instead of breaking a snapshot.
            found=subprocess.run(["git","grep","-l","-F",ident,"--",".",":(exclude)data/history_cache/production_replay/**"],cwd=ROOT,capture_output=True,text=True)
            if found.returncode not in (0,1) or found.stdout.strip():
                raise ValueError("External replay snapshot reference: "+found.stdout[:500])
    for p in manifest_dir.glob("*.json"):p.unlink()
    for ident,m in new_archives.items():write(manifest_dir/(ident+".json"),m)
    write(REPLAY/"manifest.json",new_archives[remap[active["snapshotId"]]])
    for p in REPLAY.glob("*/research-verification.json"):convert_file(p)
    source_changes()
    # Keep an explicit migration record, but no runtime offset conversion.
    doc=ROOT/"docs/RESEARCH-RENEWAL-R201.md"
    text=doc.read_text()
    text=text.replace("公開ラウンド番号は内部番号から108を引いた値（現行区間）。","内部・公開ラウンド番号を統一（R196停止境界）。")
    for a,b in (("R195（内部303）","R195"),("R196〜R200（内部304〜308）","R196〜R200"),("R201（内部309）","R201")):
        text=text.replace(a,b)
    doc.write_text(text+"\n- R195までの公開履歴を保持し、次回内部番号を196へ統一。旧研究記録は現行ツリーから除去し、移行前Git履歴は保全。\n")
    # New Python process loads patched modules. Exclude only timestamps and
    # content-addressed replay manifest ID, not scores, labels or decisions.
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        p=Path(d)/"after.json"
        subprocess.run(["python","scripts/build_lab_dashboard.py","--output",str(p)],cwd=ROOT,check=True)
        after=read(p)
    def comparable(data):
        return {k:data[k] for k in ("round","completedRounds","candidateEvaluations","candidateYearEvaluations","history","comparison","parentPools","shadow","maintenance","rounds","state")}
    assert comparable(before)==comparable(after), "Public history or scores changed"
    assert before["production"]["events"]==after["production"]["events"], "Adoption history changed"
    assert {k:v for k,v in before["production"]["replay"].items() if k!="snapshotId"}=={k:v for k,v in after["production"]["replay"].items() if k!="snapshotId"}
    assert read(STORE/"state.json")["round"]==NEXT
    assert not (old/str(NEXT)).exists()
    print("MIGRATION VERIFIED",LAST,"completed rounds, next",NEXT,flush=True)

if __name__=="__main__":
    migrate()
