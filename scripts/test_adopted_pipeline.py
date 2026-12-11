"""Integrated index adoption, real fitting, historical code restoration and
next-round comparator. No live source, report, event or manifest is modified.
Run in the pinned CI environment, with an actual previous source revision.
"""
from copy import deepcopy
from datetime import date,timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import hashlib
import json
import os
import shutil
import subprocess
import continuous_lab as lab
import promotion_gate as gate
import production_replay as projection
import raw_racing_research as raw
from core.research_runtime import identity
from core.frozen_raw_days import reader
from core.prediction_fingerprint import PredictionFingerprint
from core.adopted_runtime import current
from core.adopted_controls import merge_controls
from logic_lab import bucket,ratios

def old_event(root,spec):
    commit="766006b36ee0fb9869a67d8d577888c108041c44"
    names=subprocess.check_output(["git","ls-tree","-r","--name-only",commit],cwd=root,text=True).splitlines()
    names=sorted(n for n in names if n=="requirements.txt" or (n.endswith(".py") and (n.startswith("scripts/") or "/" not in n) and not Path(n).name.startswith("test_")))
    source={n:subprocess.check_output(["git","show",commit+":"+n],cwd=root) for n in names}
    hashes={n:hashlib.sha256(data).hexdigest() for n,data in source.items()}
    runtime=identity(root)
    runtime["code"]=hashlib.sha256(json.dumps(hashes,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    digest=hashlib.sha256()
    for p in ("continuous_lab.py","theory_lab.py","single_win_d3.py","single_win_d2.py","logic_lab.py","promotion_gate.py","core/policy.py","jra/baseline_v68.py"):
        digest.update(p.encode());digest.update(source["scripts/"+p])
    return {"id":lab.spec_id(spec),"spec":spec,"codeDigest":digest.hexdigest(),
            "runtimeManifest":{"version":2,"commit":commit,"files":hashes,"runtime":runtime,
                               "python":runtime["python"],"packages":runtime["packages"]}}

def fixture_day(day,serial):
    rows=[]
    for j in range(16):
        # The synthetic pre-race score is informative, while R0 is deliberately
        # weak. This exercises both strict improvement conditions after fitting.
        winner=(j+serial)%5+1
        others=[n for n in range(1,6) if n!=winner]
        order=[winner,*others]
        hs=[{"no":n,"name":f"pipeline-test-{n}","recentIndex":95-15*order.index(n),
             "currentRun":95-15*order.index(n),"currentFlow":95-15*order.index(n),
             "currentPower":95-15*order.index(n),"today":95-15*order.index(n),
             "total":95-15*order.index(n),"expectedPopularity":order.index(n)+1,
             "recent":["80/80/80"]} for n in range(1,6)]
        rows.append({"raceId":f"pipeline-{serial}-{j}","horseCount":5,"horseFrames":{str(n):n for n in range(1,6)},
                     "prediction":{"axes":others[:2],"opponents":[others[2]],"excluded":[]},
                     "status":"miss","result":{"places":[[n] for n in order[:3]],
                         "winPayouts":[{"horses":[winner],"payout":400}],
                         "trifectas":[{"horses":order[:3],"payout":3000}]},
                     "modelMeta":{"indexDetail":{"raceConditions":{"surface":"芝","distanceM":1600},"horses":hs}}})
    return {"date":day,"races":rows}

def add_totals(rows,years,key):
    t=bucket()
    for y in years:
        for k,v in t.items():t[k]+=rows[str(y)][key][k]
    return {**t,**ratios(t)}

def main():
    root=lab.ROOT
    raw_commit=lab.head()
    spec={"family":"expanded","config":{**raw.configuration(2),"source":"existing","refit":2,"iterations":8,"window":4000,"leaves":4},
          "policy":{"edge":0.,"place":0.,"delta":0,"minWinRatio":.45}}
    chosen=old_event(root,spec);assert not current(chosen)
    history=[fixture_day((date(2024,11,1)+timedelta(days=i)).isoformat(),i) for i in range(36)]
    history.extend(fixture_day((date(2025,1,1)+timedelta(days=i)).isoformat(),36+i) for i in range(6))
    annual={y:[d for d in history if d["date"].startswith(str(y))] for y in (2024,2025)}
    target=fixture_day("2026-01-01",42)
    for r in target["races"]:r.pop("result");r["status"]="pending"
    days={d["date"]:d["races"] for d in history}
    fingers={str(y):PredictionFingerprint() for y in annual}
    def observe(i,day,rid,p):fingers[day[:4]].add(day,rid,p)
    research=raw.evaluate_config(spec["config"],[spec["policy"]],days=days,read_day=reader(root,raw_commit),prediction_sink=observe)[0]["years"]
    candidate={**chosen,"yearly":{y:v["raw_probability"] for y,v in research.items()},
               "predictionFingerprints":{y:f.value() for y,f in fingers.items()},
               "development":add_totals(research,[2024],"raw_probability"),"check":add_totals(research,[2025],"raw_probability")}
    candidate["score"]=(candidate["development"]["winROI"]+candidate["development"]["triROI"])/2
    report={"round":1,"sourceCommit":raw_commit,"rawCommit":raw_commit,"researchManifest":{"version":2},
            "developmentYears":[2024],"checkYears":[2025],"ranked":[candidate],"champion":candidate,
            "baseline":{"development":add_totals(research,[2024],"baseline"),"check":add_totals(research,[2025],"baseline")}}
    # The temporary fixture is under root so the real path/signature and
    # projection logic can be exercised without mocking file operations.
    with TemporaryDirectory(prefix=".pipeline-test-",dir=root) as temp:
        temp=Path(temp);store=temp/"research";round_path=store/"rounds/1"
        projection.write(round_path/"report.json",report)
        for y in annual:projection.write(round_path/f"{y}.json",{"totals":{"baseline":research[str(y)]["baseline"]}})
        source={}
        entries=[]
        for y,rows in annual.items():
            path=temp/f"data/history_years/{y}-01.json"
            projection.write(path,{"days":rows})
            source[str(y)]=[path]
            entries.append({"year":y,"files":[path.name],"version":"fixture","dateCount":len(rows),"raceCount":sum(len(d["races"]) for d in rows)})
        live=temp/"data/races.json";projection.write(live,{"days":[target]});source["live"]=[live]
        output=temp/"public";output.mkdir()
        index=output/"data/history_years/index.json";projection.write(index,{"years":entries})
        original={p:p.read_bytes() for paths in source.values() for p in paths}
        for path in original:
            dest=output/path.relative_to(root);dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(path,dest)
        config=store/"promotion/production.json";cache=temp/"cache";manifest=cache/"manifest.json"
        cfg={"version":gate.VERSION,"events":[]}
        def read_year(commit,year):
            assert commit==raw_commit
            return annual[year]
        with patch.multiple(projection,CACHE=cache,CONFIG=config,MANIFEST=manifest),patch.object(projection,"groups",return_value=source),patch.object(projection,"research_store",return_value=store),patch.multiple(gate,STORE=store,GATE=store/"promotion",CONFIG=config),patch.object(lab,"STORE",store),patch.object(lab,"read_year",side_effect=read_year),patch.object(gate,"today",return_value="2025-12-31"):
            hist=gate.historical_gate(candidate,report,gate.LEGACY)
            assert hist["passed"],hist
            assert gate.adoption_status(candidate,hist,gate.LEGACY,cfg,"2025-12-31")=="qualified"
            def preflight(event):
                ready=projection.prepare([event],activate=False)
                assert ready["researchVerification"] and not manifest.exists() and not config.exists()
            event=gate.new_event(cfg,chosen,gate.LEGACY,history,"promote",{"round":1,"sourceCommit":raw_commit,"historical":hist},preflight=preflight)
            assert event["effectiveDate"]=="2026-01-01"
            projection.prepare()
            assert not projection.needed()
            m=projection.load(manifest)
            projection.publish(output)
            public=projection.load(output/live.relative_to(root))["days"][0]["races"]
            # Actual live_context restores the previous source revision in a
            # separate interpreter. Actual apply_live must agree on every card.
            target_rows=deepcopy(target["races"])
            ctx=gate.live_context({"days":[target]},target["date"],target_rows)
            for race,expected in zip(target_rows,public,strict=True):
                gate.apply_live(race,target["date"],ctx)
                assert race["prediction"]==expected["prediction"]
                assert race["modelMeta"]["labProduction"]["eventId"]==event["eventId"]
            assert all(p.read_bytes()==data for p,data in original.items())
            # New round creates 96 candidates plus the fixed adopted control.
            with patch.object(gate,"today",return_value="2026-01-01"),patch.object(lab,"elite_pools",return_value={k:[] for k in lab.RESEARCH_CATEGORIES}):
                state={"round":167,"sourceCommit":raw_commit,"years":[2024,2025],"fingerprint":"fixture","historicalFingerprint":"fixture",
                       "researchManifest":{"version":2,"codeCommit":raw_commit,"runtime":identity(root)}}
                plan=lab.plan(state)
                assert len(plan["categories"])==96 and len(plan["specs"])==97
                assert plan["controls"]==[event["id"]] and plan["controlEvents"][event["id"]]==event
                reports={y:{"totals":{"baseline":research[str(y)]["baseline"]}} for y in annual}
                evidence={}
                merge_controls(root,state,plan,reports,read_year,lab.old,lab.round_dir(state),evidence)
                for y in annual:
                    assert reports[y]["totals"][event["id"]]=={k:research[str(y)]["raw_probability"][k] for k in bucket()}
                    projection.write(lab.round_dir(state)/f"{y}.json",reports[y])
                assert evidence[event["id"]]==candidate["predictionFingerprints"]
                # The control is not ranked, and ties cannot pass the gate.
                next_report={**report,"round":167,"ranked":[candidate],"controls":{event["id"]:candidate}}
                tie=gate.historical_gate(candidate,next_report,event)
                assert tie["checks"]=={"researchImprovement":False,"checkImprovement":False} and not tie["passed"]
            # Corrupt an active snapshot: publication fails, preparation
            # rebuilds it from frozen code, leaving canonical data unchanged.
            group=projection.group_for_manifest(m,"live");group.write_text("{}")
            try:projection.publish(output)
            except (ValueError,KeyError):pass
            else:raise AssertionError("Corrupt index projection published")
            projection.prepare()
            assert projection.load(manifest)==m
            assert all(p.read_bytes()==data for p,data in original.items())
        print("ADOPTED INDEX PIPELINE",json.dumps({"oldSource":chosen["runtimeManifest"]["commit"],"researchRaces":sum(len(d["races"]) for d in history),"liveRaces":len(target["races"]),"theories":96,"controls":1,"preflight":True,"publication":True,"frozenRuntime":True,"nextRound":True,"recovery":True,"productionUntouched":True}),flush=True)

if __name__=="__main__":
    if os.environ.get("GITHUB_ACTIONS")=="true":main()
    else:print("Historical source integration requires the pinned CI runtime")
