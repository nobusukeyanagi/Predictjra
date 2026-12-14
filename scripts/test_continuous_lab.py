#!/usr/bin/env python3
from continuous_lab import fixed_grid,choose,features,GRID_COUNT,component_features
from settlement_rules import main_horse
rows=[dict(horse_number=i,_total=90-i,_recent=90-i,_field=6,_rank=i,_expected_popularity=i,
           _today=80,_legacy_ev=50,d3_win_prob=.25-.025*i,d3_top3_prob=.8-.08*i,
           d3_market_prob=.22-.025*i,d3_ev=.6+.1*i,d3_edge=1.,d3_payout_ev=1.,direct_ev=.6+.1*i,
           current_run=.7,current_flow=.7,current_power=.7,today_index=.7,recent_index=.7) for i in range(1,7)]
for n in range(GRID_COUNT):
    for spec in fixed_grid(n):
        p=choose(rows,{1},4,spec)
        assert main_horse(p)==p["axes"][0]
        assert len(set(p["axes"]+p["opponents"]))==len(p["axes"]+p["opponents"])
        assert len(p["axes"]+p["opponents"])==4+spec["delta"]
        assert (1 not in p["axes"]+p["opponents"]) if spec["danger"] else not p["excluded"]
r={"raceId":"202601010101","horseCount":5,"prediction":{"axes":[1,2],"opponents":[3],"excluded":[4]},"danger":[4],
   "result":{"places":[[1],[2],[3]],"winPayouts":[{"horses":[1],"payout":300}]},
   "modelMeta":{"nonStarters":[5],"indexDetail":{"horses":[{"no":i,"recent":["50/60/70"],"total":80-i,"rank":i,"expectedPopularity":i} for i in range(1,6)]}}}
pre=features("2026-01-04",r)
assert len(pre)==5 and not any(x["is_winner"] or x["win_payout"] for x in pre)
assert len(pre[0]["components"])==29 and len(pre[0]["market"])==6
print("PASS continuous research grids, betting contract, and strict target-result isolation")

# Migration and uninterrupted round progression.
import continuous_lab as lab
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
with TemporaryDirectory() as directory:
    root=Path(directory);store=root/"lab"
    old_state={"version":lab.VERSION,"epoch":3,"round":4,"sourceCommit":"frozen",
               "fingerprint":"unchanged","historicalFingerprint":"history","years":[2022,2023,2024,2025],"reports":[]}
    with patch("promotion_gate.config",return_value={"events":[]}),patch.object(lab,"ROOT",root),patch.object(lab,"STORE",store),patch.object(lab,"STATE",store/"state.json"),patch.object(lab,"fingerprint",return_value="unchanged"),patch.object(lab,"head",return_value="fresh"),patch.object(lab,"historical_fingerprint",return_value="history") as history,patch.object(lab,"research_manifest",return_value={"codeCommit":"fresh"}):
        lab.write(lab.STATE,old_state)
        legacy=store/"epochs"/"3"/"4"
        lab.write(legacy/"plan.json",{"sourceCommit":"frozen","specs":{}})
        migrated=lab.state()
        assert migrated["round"]==21 and lab.round_dir(migrated)==legacy
        assert lab.prepare_round(migrated,[])==migrated
        next_state={**migrated,"round":22};next_state.pop("legacyPath")
        next_state=lab.prepare_round(next_state,[])
        assert next_state["sameSnapshot"] and next_state["sourceCommit"]=="frozen"
        first=lab.plan(next_state)
        assert len(first["specs"])==96 and lab.plan(next_state)==first
        assert list(first["categories"].values()).count("selection-evolve")==24
        assert list(first["categories"].values()).count("selection-explore")==24
        next_state["round"]=23
        second=lab.plan(next_state)
        assert not set(first["specs"])&set(second["specs"])
        assert lab.active()
        next_state["round"]=24
        with patch.object(lab,"fingerprint",return_value="changed"):
            fresh=lab.prepare_round(next_state,[])
            assert not fresh["sameSnapshot"] and fresh["sourceCommit"]=="fresh"
        with patch.object(lab,"fingerprint",return_value="unchanged"):
            history.return_value="corrected-history"
            corrected=lab.prepare_round(next_state,[])
            assert not corrected["sameSnapshot"] and corrected["sourceCommit"]=="fresh"
        assert first["researchManifest"]["specFingerprint"]==lab.sha(first["specs"])
        assert lab.report_number({"epoch":1,"round":0})==1
        assert lab.report_number({"round":24})==24
print("PASS continuous numbering, legacy checkpoint migration, unique candidate plans and new data")

# The existing data partition already implements fixed 2022-24 research and
# expanding 2025+ validation. New dates enter only after the current plan.
assert tuple(lab.DEV)==(2022,2023,2024)
with TemporaryDirectory() as directory:
    root=Path(directory);store=root/"lab"
    s={"version":lab.VERSION,"round":100,"sourceCommit":"old","fingerprint":"old","years":[2022,2023,2024,2025,2026]}
    with patch.object(lab,"STORE",store),patch.object(lab,"head",return_value="new"),patch.object(lab,"historical_fingerprint",return_value="history"),patch.object(lab,"research_manifest",return_value={"codeCommit":"new"}),patch.object(lab,"fingerprint",return_value="new"),patch.object(lab.extension,"ready_years",return_value=[]) as ready_years,patch.object(lab,"live_complete",return_value=[{"date":"2026-12-31"},{"date":"2027-01-02"}]):
        lab.write(lab.round_dir(s)/"plan.json",{"sourceCommit":"old","specs":{}})
        assert lab.prepare_round(s,[])==s
        s={**s,"round":101}
        next_state=lab.prepare_round(s,[])
        assert [y for y in next_state["years"] if y in lab.DEV]==[2022,2023,2024]
        assert [y for y in next_state["years"] if y not in lab.DEV]==[2025,2026,2027]
        assert next_state["sourceCommit"]=="new"
        ready_years.return_value=[2021]
        expanded=lab.prepare_round(s,[])
        assert expanded["years"]==[2021,2022,2023,2024,2025,2026,2027]
        assert not expanded["sameSnapshot"]
print("PASS verified historical extension and expanding validation years at round boundary")

with TemporaryDirectory() as directory:
    root=Path(directory);store=root/"lab"
    with patch("promotion_gate.config",return_value={"events":[]}),patch.object(lab,"ROOT",root),patch.object(lab,"STORE",store),patch.object(lab,"head",return_value="raw-frozen"):
        s={"round":123,"sourceCommit":"frozen","reports":[]}
        p=lab.plan(s)
        assert len(p["specs"])==96
        assert all(list(p["categories"].values()).count(k)==24 for k in lab.RESEARCH_CATEGORIES)
        from core.research_generation import VERSION as generation_version
        assert p["generationPolicy"]==generation_version
        assert sum(v=="fresh" for v in p["origins"].values())==48
        assert all(not p["lineage"][k]["parentIds"] for k,c in p["categories"].items() if c.endswith("-explore"))
        assert p==lab.plan(s)
print("PASS 96 distinct categorized research theories")

# Both generation methods feed one research-only archive per theory family.
with TemporaryDirectory() as directory:
    root=Path(directory);store=root/"lab"
    with patch.object(lab,"ROOT",root),patch.object(lab,"STORE",store):
        from raw_racing_research import configuration
        def record(category,score,n):
            spec={"family":"expanded","config":configuration(n),"policy":{"edge":0.,"place":0.,"delta":0}} if category.startswith("index") else {"family":"index","main":"prob","second":n,"other":0.,"delta":0,"danger":False}
            return {"id":lab.spec_id(spec),"spec":spec,"category":category,"development":{"winStake":100,"triStake":100,"win":score,"tri":score}}
        records=[record(k,100-i*10,i+1) for i,k in enumerate(lab.RESEARCH_CATEGORIES)]
        lab.write(store/"rounds"/"124"/"report.json",{"ranked":records})
        pools=lab.elite_pools({"reports":[]})
        assert set(pools)=={"selection","index"}
        assert all(len(pools[k])==2 for k in pools)
        assert lab.load(store/"elite_pools.json")["version"]==4
        assert lab.elite_pools({"reports":[]})==pools
print("PASS merged durable research parent pools")

# Changes outside the result field must invalidate the completed-day identity.
from copy import deepcopy
fixture=[{"date":"2026-12-06","races":[{"raceId":"a","result":{"places":[[1]]},"status":"hit","modelMeta":{"indexDetail":{"horses":[{"no":1,"total":70}]}}}]}]
fp=lab.fingerprint(fixture)
corrected=deepcopy(fixture)
corrected[0]["races"][0]["modelMeta"]["indexDetail"]["horses"][0]["total"]=71
assert lab.fingerprint(corrected)!=fp
corrected=deepcopy(fixture)
corrected[0]["races"][0]["result"]["places"]=[[2]]
assert lab.fingerprint(corrected)!=fp
assert lab.fingerprint(deepcopy(fixture))==fp
# Historical identities use actual Git tree objects; unrelated commits must not
# invalidate data. Use a small isolated repository, not production history.
import subprocess
with TemporaryDirectory() as tmp:
    root=Path(tmp)
    def git(*args):return subprocess.check_output(["git",*args],cwd=root,text=True).strip()
    git("init","-q");git("config","user.name","Test");git("config","user.email","test@example.invalid")
    path=root/"data/history_years/2022-01.json";path.parent.mkdir(parents=True)
    path.write_text("original");git("add",".");git("commit","-qm","initial")
    with patch.object(lab,"ROOT",root):
        a=lab.historical_fingerprint(git("rev-parse","HEAD"),[2022])
        (root/"README").write_text("unrelated");git("add",".");git("commit","-qm","unrelated")
        assert lab.historical_fingerprint(git("rev-parse","HEAD"),[2022])==a
        path.write_text("corrected");git("add",".");git("commit","-qm","correction")
        assert lab.historical_fingerprint(git("rev-parse","HEAD"),[2022])!=a
print("PASS complete input fingerprint, historical correction and unrelated commit isolation")

# Fit the actual selection research model twice with identical, deterministic
# synthetic historical inputs. No downloaded data or current production state.
from datetime import date, timedelta
import numpy as np
training=[]
for i in range(80):
    day=(date(2022,1,1)+timedelta(days=i//4)).isoformat()
    race=deepcopy(r)
    race["raceId"]=f"fixture-{i}"
    race["modelMeta"]["nonStarters"]=[]
    winner=i%5+1
    remaining=[n for n in range(1,6) if n!=winner]
    race["result"]={"places":[[winner],[remaining[0]],[remaining[1]]],
                    "winPayouts":[{"horses":[winner],"payout":200+(i%7)*100}]}
    for horse in race["modelMeta"]["indexDetail"]["horses"]:
        horse["total"]=60+(horse["no"]*7+i*3)%35
    training.extend(lab.features(day,race,True))
target=deepcopy(r)
target["raceId"]="future-fixture"
target_day="2022-02-01"
before=lab.features(target_day,target)
changed=deepcopy(target)
changed["result"]={"places":[[5],[4],[3]],"winPayouts":[{"horses":[5],"payout":50000}]}
changed["modelMeta"]["nonStarters"]=[1,2]
changed["status"]="miss"
assert before==lab.features(target_day,changed), "Target outcome leaked into selection features"
assert all(x["date"]<target_day for x in training)
families=("index","components","market","ensemble")
a=lab.Model(families).fit(deepcopy(training)).score(deepcopy(before))
b=lab.Model(families).fit(deepcopy(training)).score(lab.features(target_day,changed))
for family in families:
    assert [x["horse_number"] for x in a[family]]==[x["horse_number"] for x in b[family]]
    for key in ("d3_win_prob","d3_top3_prob","d3_ev","direct_ev"):
        np.testing.assert_allclose([x[key] for x in a[family]],[x[key] for x in b[family]],rtol=0,atol=1e-12)
    spec=next(x for g in range(lab.GRID_COUNT) for x in lab.fixed_grid(g) if x["family"]==family) if family!="ensemble" else {**lab.fixed_grid(0)[0],"family":"ensemble"}
    assert lab.choose(a[family],set(),4,spec)==lab.choose(b[family],set(),4,spec)
print("PASS reproducible fitted research models and target outcome perturbation")

# Reusing the expensive joint probability matrix must not change any picks.
# Use the same scored family, then a fresh cache for a different race/family.
grammar=lab.theory.genome({"family":"index","main":"balanced"})
cached={}
expected=lab.choose(rows,set(),4,grammar)
with patch.object(lab.theory,"joint_matrix",wraps=lab.theory.joint_matrix) as matrix:
    assert lab.choose(rows,set(),4,grammar,joint_cache=cached)==expected
    assert lab.choose(rows,set(),4,grammar,joint_cache=cached)==expected
    assert matrix.call_count==1
    assert lab.choose(rows,set(),4,grammar,joint_cache={})==expected
    assert matrix.call_count==2
independent={**grammar,"pairMode":"independent"}
unused={**independent,"jointPower":1.4,"marketPower":.9}
assert lab.theory.effective_identifier(independent)==lab.theory.effective_identifier(unused)
assert lab.choose(rows,set(),4,independent)==lab.choose(rows,set(),4,unused)
assert lab.theory.effective_identifier(independent)!=lab.theory.effective_identifier({**independent,"second":.79})
print("PASS equivalent theory detection and race-scoped joint matrix reuse")

# Optional lineage metadata is observational and leaves generation unchanged.
parents=[lab.theory.genome({"family":"index","main":"balanced"}),lab.theory.genome({"family":"market","main":"direct"})]
lineage={}
generated=lab.theory.evolve(200,3,parents,24,lineage=lineage)
assert generated==lab.theory.evolve(200,3,parents,24)
assert set(lineage)=={lab.spec_id(s) for s in generated}
assert all(set(v["parentIds"])<={lab.spec_id(p) for p in parents} for v in lineage.values())
assert all(len(v["parentIds"])==2 for v in lineage.values())
fresh={}
lab.theory.evolve(200,3,[],24,lineage=fresh)
assert all(not v["parentIds"] for v in fresh.values())
def roi(win,tri):return {"winROI":win,"triROI":tri}
record={"yearly":{"2022":roi(100,120),"2023":roi(80,100),"2025":roi(60,80)},
        "development":roi(90,110),"check":roi(60,80)}
before=deepcopy(record)
diag=lab.stability_diagnostics(record,{"2022":roi(90,100),"2023":roi(100,100),"2025":roi(90,90)},[2022,2023],[2025])
assert diag["development"]["scoreRange"]==20
assert diag["development"]["yearsBelowBaseline"]==1
assert diag["check"]["yearsBelowBaseline"]==1
assert diag["developmentMinusCheck"]==30
assert record==before and diag["notIndependentHoldout"]
print("PASS deterministic parent lineage and read-only annual stability diagnostics")


# Year rollover: retain previous live years, include only fully settled dates
# of a new year, and use the frozen source revision rather than current time.
from core.policy import LIVE_HISTORY_START, validation_year
from build_lab_dashboard import validation_end
import build_lab_dashboard as dashboard
import json
def rollover_day(day, complete=True):
    return {"date":day,"races":[{"raceId":day+"-r1","status":"hit" if complete else "pending",
                              "result":{"places":[[1]]} if complete else None}]}
rollover=[rollover_day("2026-12-27"),rollover_day("2027-01-02"),
          rollover_day("2027-01-03",False),rollover_day("2028-01-01"),
          rollover_day("2028-01-02",False)]
assert LIVE_HISTORY_START==2026
assert [d["date"] for d in lab.live_complete(rollover)]==["2026-12-27","2027-01-02","2028-01-01"]
with patch.object(lab.old,"source",return_value={"days":rollover}) as source:
    assert [d["date"] for d in lab.read_year("frozen",2027)]==["2027-01-02"]
    assert [d["date"] for d in lab.read_year("frozen",2028)]==["2028-01-01"]
    assert all(call.args==("frozen","data/races.json") for call in source.call_args_list)
    try:lab.read_year("frozen",2029)
    except ValueError:pass
    else:raise AssertionError("Empty future year accepted")
assert validation_year(2027) and validation_year(2028)
with patch.object(dashboard.subprocess,"check_output",return_value=json.dumps({"days":rollover}).encode()):
    assert validation_end({"checkYears":[2025,2026,2027],"sourceCommit":"frozen"})=="2027-01-02"
    assert validation_end({"checkYears":[2025,2026,2027,2028],"sourceCommit":"frozen"})=="2028-01-01"
print("PASS 2027/2028 rollover, complete-day filtering and immutable validation end")


# Paired month resampling is deterministic and uses sums of stakes/returns.
from core.research_stability import paired_month_variation
months={}
for month in range(1,7):
    baseline=dict(n=10,win=1000,tri=6000,winStake=1000,triStake=6000)
    candidate={**baseline,"win":1200,"tri":7200}
    months[f"2022-{month:02}"]={"baseline":baseline,"candidate":candidate}
total={k:{field:sum(m[k][field] for m in months.values()) for field in months["2022-01"][k]} for k in ("baseline","candidate")}
reports={2022:{"monthly":months,"totals":total}}
result=paired_month_variation(reports,"candidate",[2022])
assert result["available"] and result["months"]==6 and result["positiveFraction"]==1
assert abs(result["observedGap"]-20)<1e-9 and abs(result["gapP025"]-20)<1e-9
assert result==paired_month_variation(reports,"candidate",[2022])
assert not paired_month_variation(reports,"unknown",[2022])["available"]
bad=deepcopy(reports);bad[2022]["totals"]["candidate"]["win"]+=1
assert not paired_month_variation(bad,"candidate",[2022])["available"]
print("PASS paired monthly sensitivity, coverage checks and deterministic resampling")

# Generate a complete R184 plan with all nine existing parents, and verify
# that every parent is the primary seed of exactly three distinct theories.
from core.research_generation import NINE_PARENT_VERSION,select_nine_parents
from core.policy import NINE_PARENT_START
from collections import Counter
with TemporaryDirectory() as directory:
    root=Path(directory);store=root/"lab"
    entries=[]
    for k in range(18):
        spec=lab.theory.genome({"family":lab.theory.FAMILIES[k%4],"main":"balanced"})
        spec["winPower"]=round(.3+k*.06,2)
        entries.append({"id":lab.spec_id(spec),"spec":spec,"score":100-k,"temporal":{"score":80+k},"category":"selection-explore" if k%3==2 else "selection-evolve"})
    parents=select_nine_parents(entries,lab.theory.effective_identifier)
    assert len(parents)==9
    with patch("promotion_gate.config",return_value={"events":[]}),patch.object(lab,"ROOT",root),patch.object(lab,"STORE",store),patch.object(lab,"head",return_value="raw-frozen"),patch.object(lab,"elite_pools",return_value={"selection":parents,"index":[]}):
        state={"round":NINE_PARENT_START,"sourceCommit":"frozen","reports":[]}
        plan=lab.plan(state)
        assert plan["generationPolicy"]==NINE_PARENT_VERSION
        assert len(plan["specs"])==108 and Counter(plan["categories"].values())=={k:27 for k in lab.RESEARCH_CATEGORIES}
        assert Counter(plan["lineage"][k]["parentIds"][0] for k,v in plan["categories"].items() if v=="selection-evolve")=={e["id"]:3 for e in parents}
        assert plan==lab.plan(state)
print("PASS R184 108-theory plan, per-parent quota and frozen resume")
