"""Canonical round numbering and unchanged evaluation totals."""
import json
import re
import sys
from pathlib import Path
from build_lab_dashboard import public_round, public_theory_label, theory_numbers, round_number, STORE, current_parent_evidence, match_parent_record

from build_lab_dashboard import recent_round_durations, category_check_medians
from core.policy import RESEARCH_CATEGORIES
from datetime import datetime, timezone, timedelta
def timing_commit(message, seconds):
    return {"commit":{"message":message,"author":{"date":(datetime(2026,12,14,tzinfo=timezone.utc)+timedelta(seconds=seconds)).isoformat()}}}
starts="Logic Lab: checkpoint continuous research and prospective trials"
ends="Logic Lab: merge verified parallel research tasks"
timings=[]
for i in range(12):
    timings.extend([timing_commit(starts,i*1000),timing_commit(ends,i*1000+100+i)])
timings.append(timing_commit(starts,12000))
assert recent_round_durations(timings[::-1])==list(range(102,112))
assert recent_round_durations([timing_commit(ends,10)])==[]
assert recent_round_durations([timing_commit(ends,30),timing_commit(starts,20),timing_commit(starts,10)])==[20]
# Medians use each theory's stake-weighted validation score; old rounds have no categories.
def validation_record(key,value,category=None):
    row={"id":key,"yearly":{"2024":{"win":99999,"tri":99999,"winStake":100,"triStake":100},
        "2025":{"win":value,"tri":value,"winStake":100,"triStake":100},
        "2026":{"win":value*3,"tri":value*3,"winStake":300,"triStake":300}}}
    if category:row["category"]=category
    return row
group=RESEARCH_CATEGORIES[0]
report={"checkYears":[2025,2026],"ranked":[validation_record("a",20,group),validation_record("b",80),validation_record("c",1000,group)]}
plan={"categories":{"a":group,"b":group,"c":group},"controls":["c"]}
medians=category_check_medians(report,plan)
assert medians[group]==50 and all(medians[k] is None for k in RESEARCH_CATEGORIES[1:])
assert all(v is None for v in category_check_medians({"checkYears":[2025],"ranked":[validation_record("a",100)]},{}).values())
assert category_check_medians(report,{"categories":{**plan["categories"],"missing":group},"controls":["c"]})[group] is None
assert public_round(0) is None
assert public_round(1)==1 and public_round(2)==2 and public_round(196)==196
assert public_round(None) is None
assert public_theory_label("R0")=="R0"
assert public_theory_label("R1-85")=="R1-85"
assert public_theory_label("R71-96")=="R71-96"
assert theory_numbers(1,{"specs":{"a":{},"b":{}}})=={"a":"R1-01","b":"R1-02"}
assert round_number({"round":179})==179
parent={"id":"a","parentRole":"score","score":90.0,"snapshot":"s"}
fixture={"round":205,"parentEvidence":{"a":{"parentRole":"score","score":90.0,"snapshot":"s"}}}
groups=current_parent_evidence(fixture,205,{"pools":{"selection-evolve":[parent]}})
assert groups["selection-evolve"]==[{"id":"a","parentRole":"score","researchScore":90.0,"snapshot":"s"}]
assert all(not v for v in current_parent_evidence(fixture,206,{"pools":{"selection-evolve":[parent]}}).values())
shared={"round":206,"generationPolicy":"shared-parents-v3","parentEvidence":{"a":{"parentPool":"selection","parentRole":"score","score":90.0,"snapshot":"s"}}}
assert current_parent_evidence(shared,206,{})=={"selection":groups["selection-evolve"],"index":[]}
assert match_parent_record(groups["selection-evolve"][0],{"score":90.0},"s")
assert not match_parent_record(groups["selection-evolve"][0],{"score":90.0},"wrong")
assert not match_parent_record(groups["selection-evolve"][0],{"score":91.0},"s")
from build_lab_dashboard import new_parent_ids
assert new_parent_ids({"round":205,"parentEvidence":{"a":{"parentRole":"score"},"b":{}}},{"round":204,"parentEvidence":{"a":{"parentRole":"temporal"},"c":{}}})=={"b"}
assert new_parent_ids({"round":205,"parentEvidence":{"a":{}}},{})==set()
assert new_parent_ids({"round":205,"parentEvidence":{"a":{}}},{"round":203,"parentEvidence":{}})==set()
# A missing class is a missing race-data field, not a separate table.
from core.race_data_coverage import combined_counts, REQUIRED, PERFORMANCE
race=lambda rid:{"raceId":rid,"horseNames":{"1":"A"}}
days={"2026-01-01":[race(str(i)) for i in range(6)]}
complete={k:"1" for k in (*REQUIRED,*PERFORMANCE)}
complete["finish_position"]="1"
incomplete={**complete,"time":""}
records={"0":{"rows":{"1":complete}},"1":{"rows":{"1":complete}},
         "2":{"rows":{"1":incomplete}},"3":{"rows":{"1":complete},"conflicts":["1:time"]}}
counts=combined_counts(days,lambda day:records,lambda day,r: r["raceId"] in {"0","2","3","4"})
assert counts=={"2026":{"expected":6,"acquired":5,"complete":1,"classKnown":4,"classMissing":2,"categoryMissing":{"race":3,"horse":2,"people":2,"performance":4,"market":2}}}
# An extension not yet activated must still have all coverage fields.
from core.race_data_coverage import extension_counts
assert extension_counts(3456,{}, {},2020)=={"expected":3456,"acquired":0,"complete":0,"classKnown":0,"classMissing":3456}
assert extension_counts(3456,{"acquired":5,"complete":2,"classKnown":4,"publicAcquired":7},{"202001010101":"GI"},2020)=={"expected":3456,"acquired":7,"complete":2,"classKnown":4,"classMissing":3452}
assert extension_counts(3456,{"acquired":3,"complete":2},{},2021)["classKnown"]==2
assert extension_counts(3456,{}, {"202001010101":"未","202001010102":"bad","202101010101":"GI"},2020)["acquired"]==1
# Pre-activation coverage uses the stored pairs, not stale aggregate counters.
from core.race_data_coverage import extension_detail, CATEGORY_KEYS, category_gaps
import tempfile,csv,io
assert category_gaps({"1":complete},{"horseNames":{"1":"A","2":"B"}},True)=={"horse","people","performance","market"}
with tempfile.TemporaryDirectory() as tmp:
    folder=Path(tmp)
    (folder/"pairs").mkdir()
    ids=["202001010101","202001010102","202001010103"]
    (folder/"calendar.json").write_text(json.dumps({"2020-01-01":ids}))
    def result_csv(values):
        values={"horse_number":"1",**values}
        out=io.StringIO()
        w=csv.DictWriter(out,fieldnames=list(values))
        w.writeheader()
        w.writerow(values)
        return out.getvalue()
    (folder/"pairs"/"2020-01-01.json").write_text(json.dumps({
        ids[0]:{"result":result_csv(complete)},ids[1]:{"result":result_csv(incomplete)}}))
    detail=extension_detail(folder,4,{ids[0]:"未",ids[1]:"未",ids[2]:"未"},2020)
    assert (detail["expected"],detail["complete"],detail["acquired"])==(4,1,3)
    assert detail["categoryMissing"]=={"race":2,"horse":2,"people":2,"performance":3,"market":2}
if len(sys.argv)>1:
    data=json.loads(Path(sys.argv[1]).read_text())
    state=json.loads((STORE/"state.json").read_text())
    assert data["round"]==public_round(round_number(state))
    timing=data.get("roundTiming")
    assert timing["round"]==data["round"] and 0<=timing["sampleCount"]<=10
    assert (timing["averageSeconds"] is None and timing["sampleCount"]<10) or (timing["sampleCount"]==10 and timing["averageSeconds"]>0)
    history=data["history"]
    assert all(h["round"]>=1 for h in history)
    assert [h["round"] for h in history]==sorted({h["round"] for h in history})
    if history:
        assert history[0]["round"]==1
    assert data["completedRounds"]==len(history)
    assert data["candidateEvaluations"]==sum(h["candidateCount"] for h in history)
    for item in history:
        assert re.fullmatch(r"R"+str(item["round"])+r"-\d+",item["champion"]["theoryNumber"])
        values=item["categoryCheckMedians"]
        from core.renewal_layout import GROUPS
        assert set(values)==set(GROUPS if item['round']>=201 else RESEARCH_CATEGORIES)
        assert all(v is None or isinstance(v,(int,float)) for v in values.values())
        if item["round"]<16:assert all(v is None for v in values.values())
        if item["round"] in (1,16,history[-1]["round"]):
            rp=STORE/"rounds"/str(item["round"])
            report=json.loads((rp/"report.json").read_text())
            plan=json.loads((rp/"plan.json").read_text())
            assert values==category_check_medians(report,plan)
            if item["round"]>=16:assert all(v is not None for v in values.values())
    for item in data["rounds"]:
        assert item["round"]==data["round"]
    comparison=data["comparison"]
    if comparison and history:
        assert comparison["label"]=="ラウンド"+str(history[-1]["round"])
        assert all(re.fullmatch(r"R"+str(history[-1]["round"])+r"-\d+",c["theoryNumber"]) for c in comparison["candidates"])
        for key in ("researchBest","validationBest","overallBest"):
            best=comparison.get(key)
            if best:
                assert best["round"] in {h["round"] for h in history}
                assert re.fullmatch(r"R"+str(best["round"])+r"-\d+",best["champion"]["theoryNumber"])
    pools=data["parentPools"]
    assert set(pools) in ({"selection-evolve","selection-explore","index-evolve","index-explore"},{"selection","index"})
    for entries in pools.values():
        nine=data["round"]>=184
        assert len(entries)<=(9 if nine else 8)
        assert all(type(e["newParent"]) is bool and type(e["usedParent"]) is bool for e in entries)
        if nine:assert all(e["parentSlot"] in (0,1,2) for e in entries)
        assert all(sum(e["parentRole"]==role for e in entries)<=limit for role,limit in ((("score",3),("temporal",3),("diversity",3)) if nine else (("score",4),("temporal",2),("diversity",2))))
        assert all(e["theoryNumber"] and isinstance(e["researchScore"],(int,float)) and (e["checkScore"] is None or isinstance(e["checkScore"],(int,float))) for e in entries)
    assert "research" not in data["rawRacing"]
    coverage=data["rawRacing"]["coverage"]
    if coverage:
        assert coverage["includesRaceClass"] is True
        for year in coverage["years"].values():
            assert 0<=year["complete"]<=year["acquired"]<=year["expected"]
            assert year["complete"]<=year["classKnown"]
            assert year["classKnown"]+year["classMissing"]==year["expected"]
            assert set(year["categoryMissing"])==set(CATEGORY_KEYS)
            assert all(0<=n<=year["expected"]-year["complete"] for n in year["categoryMissing"].values())
print("PASS public round numbering, history scope and exact candidate counts")
