"""Fixed 2020–2024 policy; atomic two-year activation and annual identity checks."""
import research_period as p
from research_extension import all_dates,validate_calendar
from unittest.mock import patch
cfg={"events":[]}
idx={"years":{}}
assert p.target_start(cfg)==2020 and p.next_year(cfg,idx)==2020
cfg["events"]=[{"event":"promote","id":str(n)} for n in range(10)]
assert p.target_start(cfg)==2020
for y in (2020,2021):
    idx["years"][str(y)]={"raceCount":3456,"completeRaces":3387,"files":["fixture"]}
assert not p.verified_years(idx)
idx.update(fixedStart=2020,activatedAt="fixture")
assert p.verified_years(idx)==[2021,2020] and p.next_year(cfg,idx) is None
idx["years"]["2020"]["completeRaces"]=3386
assert not p.verified_years(idx)
assert len(all_dates(2020))==366 and len(all_dates(2021))==365
calendar={d.isoformat():[] for d in all_dates(2021)}
with patch.dict(p.COUNTS,{2021:1}):
    calendar["2021-01-05"]=["202101010101"]
    assert validate_calendar(calendar,2021)==1
    calendar["2021-01-06"]=["202101010101"]
    try:validate_calendar(calendar,2021)
    except ValueError:pass
    else:raise AssertionError("duplicate race accepted")
print("PASS fixed two-year extension, threshold, exact annual coverage")

# Separate prior-stage budgets and checkpoint namespaces; no cross-worker writes.
from research_extension import prior_expected,prior_errors,retry_due
from pathlib import Path
from tempfile import TemporaryDirectory
import research_extension as e
import json
assert prior_expected({"h1":"馬"},{"h1":{"201901010101":"2019-01-05"},"other":{"201901010102":"2019-01-05"}})=={"201901010101":"2019-01-05"}
with TemporaryDirectory() as tmp:
    folder=Path(tmp)
    e.save(folder/"errors.json",{"2017000001":{"at":"x"},"201901010101":{"at":"y"}})
    assert set(prior_errors(folder,"horse"))=={"2017000001"}
    assert set(prior_errors(folder,"race"))=={"201901010101"}
    e.save(folder/"horse_errors.json",{})
    assert prior_errors(folder,"horse")=={}
    assert retry_due({},"x")
    # Cached data without a verified pair never substitutes for the result source.
    assert e.cached_pair(None,"202001010101","2020-01-05") is None
    assert e.cached_pair(folder,"202001010101","2020-01-05") is None
    # Young runners are marked independently of the web acquisition budget.
    assert e.mark_young_horses({"2017000001":"A","2018000001":"B","2019000001":"C"},{"2018000001":{"fixture":"saved"}})=={"2018000001":{"fixture":"saved"},"2019000001":{}}
workflow=(Path(__file__).resolve().parents[1]/".github/workflows/research-extension.yml").read_text()
assert "--minutes 25 --max-web 600" in workflow
assert "steps.save.outputs.progress == 'true'" in workflow and "gh workflow run research-extension.yml --ref main" in workflow
assert "gh workflow run production-replay.yml --ref main" in workflow
print("PASS independent extension worker checkpoints and conditional continuation")

# Prior result workers own disjoint dates and persist separate retry records.
from research_extension import prior_result_shard, prepare_prior_result_shards, merge_prior_result_errors, prior_race_error_path
with TemporaryDirectory() as tmp:
    folder=Path(tmp)
    days={"201901010101":"2019-01-05","201901010201":"2019-01-06"}
    keys=list(days)
    assert prior_result_shard(days[keys[0]])!=prior_result_shard(days[keys[1]])
    original={k:{"at":"fixture","error":"fixture"} for k in keys}
    e.save(folder/"race_errors.json",original)
    prepare_prior_result_shards(folder,days)
    for k in keys:
        assert e.period.load(prior_race_error_path(folder,prior_result_shard(days[k])),{})=={k:original[k]}
    e.save(prior_race_error_path(folder,prior_result_shard(days[keys[0]])),{})
    prepare_prior_result_shards(folder,days)
    merge_prior_result_errors(folder)
    assert e.period.load(folder/"race_errors.json",{})=={keys[1]:original[keys[1]]}
print("PASS disjoint prior race day shards and resumable retry checkpoints")

# Period acquisition may finish during the last five three-year rounds.
with TemporaryDirectory() as tmp:
    root=Path(tmp)
    maintenance=root/"scripts/research_maintenance.json"
    assert not p.activation_deferred(root)
    maintenance.parent.mkdir()
    maintenance.write_text(json.dumps({"pauseAfterRound":200,"deferExtensionActivation":True}))
    assert p.activation_deferred(root)
    assert not p.ready_years(root)
    assert p.target(root)==2020
    maintenance.write_text(json.dumps({"pauseAfterRound":200}))
    assert not p.activation_deferred(root)
print("PASS independent acquisition and explicit period activation hold")

# Meeting the activation threshold must not stop the acquisition of missing fields.
assert not e.acquisition_finished({"acquired":3456,"complete":3404,"rate":3404/3456},2021)
assert not e.acquisition_finished({"acquired":3455,"complete":3455,"rate":3455/3456},2020)
assert e.acquisition_finished({"acquired":3456,"complete":3456,"rate":1.0},2021)
# The two early exits in acquire must both use the acquisition goal, not the gate.
import inspect
assert inspect.getsource(e.acquire).count("if acquisition_finished(status,year):return True")==2
print("PASS continue collection beyond activation threshold")

# Only transient horse-page HTTP 500 may use the shorter retry interval.
from datetime import datetime, timedelta, timezone
now=datetime(2026,12,15,tzinfo=timezone.utc)
hid="2017000001"
url="https://sports.yahoo.co.jp/keiba/directory/horse/"+hid+"/"
for age,code,want in [(5,"500 Server Error",True),(3,"500 Server Error",False),(5,"403 Client Error",False),(5,"429 Client Error",False),(6,"429 Client Error",True),(5,"500 Server Error and 429",False)]:
    errors={hid:{"at":(now-timedelta(hours=age)).isoformat(),"error":url+": "+code}}
    assert e.horse_retry_due(errors,hid,now)==want
print("PASS bounded transient horse-page retry; access restriction backoff unchanged")

# Each successful reconstruction is independently persisted; activation is a third run.
from unittest.mock import MagicMock
with TemporaryDirectory() as tmp:
    root=Path(tmp);base=root/p.REL
    index={"years":{}}
    def fake_rebuild(year):
        path=base/str(year)/"years"/"01.json";path.parent.mkdir(parents=True,exist_ok=True);path.write_text(str(year))
        index["years"][str(year)]={"raceCount":3456,"completeRaces":3456,"files":[str(path.relative_to(root))]}
    with patch.object(e,"ROOT",root),patch.object(e,"BASE",base),patch.object(e,"preflight_settlements"),patch.object(e,"rebuild_inputs",side_effect=lambda y:str(y)),patch.object(p,"registry",return_value=index),patch.object(p,"activation_deferred",return_value=False),patch.object(e,"rebuild",side_effect=fake_rebuild) as rebuild:
        e.advance_rebuild();assert rebuild.call_count==1 and not p.verified_years(index)
        e.advance_rebuild();assert rebuild.call_count==2 and not p.verified_years(index)
        e.advance_rebuild();assert rebuild.call_count==2 and p.verified_years(index)==[2021,2020]
        assert e.checkpoint_valid(index,2020,"2020")
        (base/"2020"/"years"/"01.json").write_text("corrupt")
        assert not e.checkpoint_valid(index,2020,"2020")
print("PASS annual reconstruction checkpoints, atomic activation and output integrity")
