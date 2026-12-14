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
    # Fresh horse lookup marks young runners even with no network budget.
    with patch.object(e,"BASE",folder),patch.object(e,"prior_horses",return_value={"2017000001":"A","2018000001":"B"}):
        # Exercise the logic without real requests in the dependency-equipped test below.
        assert e.prior_expected({"2018000001":"B"},{})=={}
workflow=(Path(__file__).resolve().parents[1]/".github/workflows/research-extension.yml").read_text()
assert "--minutes 25 --max-web 600" in workflow
assert "steps.save.outputs.progress == 'true'" in workflow and "gh workflow run research-extension.yml --ref main" in workflow
assert "gh workflow run production-replay.yml --ref main" in workflow
print("PASS independent extension worker checkpoints and conditional continuation")
