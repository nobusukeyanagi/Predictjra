#!/usr/bin/env python3
"""Optional score-cache transport only; never writes frozen research evidence.

The actual worker still verifies key, digest, runtime, yearly race coverage and
horse-score shape. An absent, stale or invalid cache is simply recomputed.
"""
import os
import re
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import json

ROOT=Path(__file__).resolve().parents[2]
CACHE=ROOT/".ci-renewal-cache"
SHARED=ROOT/".ci-renewal-shared-scores"
MAX_BYTES=256*1024*1024
MAX_FILE=64*1024*1024
NAME=re.compile(r"[0-9a-f]{64}\.json\.gz")

def valid_files(root,kind=None):
    return [p for p in root.rglob("*.json.gz")
            if p.is_file() and not p.is_symlink() and NAME.fullmatch(p.name)
            and (kind is None or p.parent.name==kind)
            and p.parent.name in ("selection-scores","index-scores")]

def prune(root,budget=MAX_BYTES):
    files=sorted(valid_files(root),key=lambda p:(p.stat().st_mtime_ns,str(p)),reverse=True)
    used=0;kept=0
    for p in files:
        size=p.stat().st_size
        if size>MAX_FILE or used+size>budget:
            p.unlink()
        else:
            used+=size;kept+=1
    print(f"GENERATION CACHE {kept} files, {used} bytes",flush=True)
    return kept

def copy_matching(generation,target,names):
    target.mkdir(parents=True,exist_ok=True)
    by_name={}
    for p in sorted(valid_files(generation,"selection-scores"),key=str):
        if p.name in names and p.stat().st_size<=MAX_FILE:
            by_name.setdefault(p.name,p)
    copied=0
    for name,p in by_name.items():
        dst=target/name
        if not dst.exists():
            tmp=dst.with_suffix(".tmp")
            try:
                shutil.copyfile(p,tmp)
                os.replace(tmp,dst)
                copied+=1
            finally:
                tmp.unlink(missing_ok=True)
    return copied

def scope(n,mid,manifest):
    """Key the score archive by actual family set and all annual input keys."""
    from core.renewal_envelope import read_envelope
    from core.renewal_generation import score_families,structure
    from core.research_runtime import identity
    from core.renewal_layout import fingerprint
    from core import selection_score_cache as sx
    import continuous_lab as lab
    plan=read_envelope(ROOT/"data/history_cache/continuous_lab/renewal_sessions"/str(n)/"plan.json.gz")
    if plan["round"]!=n or plan["runtime"]!=identity(ROOT) or mid not in plan["tasks"]:
        raise ValueError("shared score plan/runtime mismatch")
    model=plan["tasks"][mid]["model"]
    if structure(model)["family"]=="expanded":
        print("SHARED SCORE CACHE: expanded stream uses separate model-specific cache")
        return
    families=score_families(model)
    names=[]
    for y in plan["years"]:
        days=lab.read_year(plan["sourceCommit"],y)
        names.append(sx.cache_key(days,y,families,plan["runtime"],lab.MIN_TRAIN,lab.REFIT_DATES)+".json.gz")
    if len(names)!=len(set(names)):
        raise ValueError("duplicate annual score key")
    prefix="renewal-shared-selection-v1-"+fingerprint(plan["runtime"])+"-"+fingerprint(families)+"-"
    key=prefix+fingerprint(names)
    manifest.write_text(json.dumps({"names":names,"key":key}),encoding="utf-8")
    with open(os.environ["GITHUB_OUTPUT"],"a",encoding="utf-8") as f:
        f.write(f"key={key}\nprefix={prefix}\n")
    print("SHARED SCORE FAMILY",",".join(families),flush=True)

def manifest_names(manifest):
    if not manifest.is_file():return set()
    names=json.loads(manifest.read_text(encoding="utf-8"))["names"]
    if not names or any(not NAME.fullmatch(n) for n in names) or len(set(names))!=len(names):
        raise ValueError("invalid annual score manifest")
    return set(names)

def seed_manifest(manifest):
    names=manifest_names(manifest)
    if not names:return
    target=CACHE/"scores"/"selection-scores"
    # Prefer existing per-model cache, then full-period shared scores, then
    # preparation scores. Actual worker checks every copied payload.
    copied=copy_matching(SHARED,target,names)
    copied+=copy_matching(CACHE/"generation",target,names)
    print(f"SHARED SCORE SEED {copied} matching annual files",flush=True)

def export_manifest(manifest):
    names=manifest_names(manifest)
    if not names:return False
    # Never save a partial archive under an exact full-period key.
    source=CACHE/"scores"/"selection-scores"
    if any(not (source/n).is_file() or (source/n).is_symlink() or (source/n).stat().st_size>MAX_FILE for n in names):
        return False
    if sum((source/n).stat().st_size for n in names)>MAX_BYTES:return False
    shutil.rmtree(SHARED,ignore_errors=True)
    target=SHARED/"selection-scores"
    copied=copy_matching(source,target,names)
    print(f"SHARED SCORE EXPORT {copied} annual files",flush=True)
    return copied==len(names)

def seed(n,mid):
    # Compatibility with older workflow definitions during rolling upgrades.
    with TemporaryDirectory() as tmp:
        manifest=Path(tmp)/"scope.json"
        scope(n,mid,manifest)
        seed_manifest(manifest)

def self_test():
    with TemporaryDirectory() as tmp:
        root=Path(tmp);generation=root/"generation";target=root/"worker"
        a="a"*64+".json.gz";b="b"*64+".json.gz";c="c"*64+".json.gz"
        src=generation/"retained"/"0"/"selection-scores";src.mkdir(parents=True)
        (src/a).write_bytes(b"exact")
        (src/b).write_bytes(b"unrelated")
        (src/"invalid.json.gz").write_bytes(b"ignored")
        other=generation/"retained"/"1"/"index-scores";other.mkdir(parents=True)
        (other/c).write_bytes(b"index")
        assert copy_matching(generation,target,{a,c})==1
        assert (target/a).read_bytes()==b"exact" and not (target/b).exists() and not (target/c).exists()
        (target/a).write_bytes(b"worker")
        assert copy_matching(generation,target,{a})==0 and (target/a).read_bytes()==b"worker"
        assert prune(generation,0)==0 and not valid_files(generation)
        assert (target/a).read_bytes()==b"worker"
        # Exact key manifest, no partial save, preservation of already present files.
        from unittest.mock import patch
        manifest=root/"manifest.json"
        manifest.write_text(json.dumps({"names":[a,b]}))
        local=root/"local";shared=root/"shared"
        scores=local/"scores"/"selection-scores";scores.mkdir(parents=True)
        (scores/a).write_bytes(b"first")
        with patch.object(sys.modules[__name__],"CACHE",local),patch.object(sys.modules[__name__],"SHARED",shared):
            assert not export_manifest(manifest)
            (scores/b).write_bytes(b"second")
            assert export_manifest(manifest)
            (scores/b).unlink()
            seed_manifest(manifest)
            assert (scores/a).read_bytes()==b"first" and (scores/b).read_bytes()==b"second"
        manifest.write_text(json.dumps({"names":["../unsafe"]}))
        try:manifest_names(manifest)
        except ValueError:pass
        else:raise AssertionError("unsafe manifest accepted")
    print("PASS generation cache transport, isolation, budget and existing score preservation")

if __name__=="__main__":
    mode=sys.argv[1]
    if mode=="prune":
        kept=prune(CACHE/"generation")
        with open(os.environ["GITHUB_OUTPUT"],"a",encoding="utf-8") as f:
            f.write("has_scores="+str(bool(kept)).lower()+"\n")
    elif mode=="scope":scope(int(sys.argv[2]),sys.argv[3],Path(sys.argv[4]))
    elif mode=="seed-manifest":seed_manifest(Path(sys.argv[2]))
    elif mode=="export":
        complete=export_manifest(Path(sys.argv[2]))
        with open(os.environ["GITHUB_OUTPUT"],"a",encoding="utf-8") as f:
            f.write("complete="+str(complete).lower()+"\n")
    elif mode=="seed":seed(int(sys.argv[2]),sys.argv[3])
    elif mode=="self-test":self_test()
    else:raise ValueError("unknown generation cache mode")
