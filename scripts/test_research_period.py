"""Synthetic checks for adoption-triggered, contiguous annual expansion."""
import research_period as p
from research_extension import all_dates,validate_calendar
from unittest.mock import patch
cfg={"events":[]}
idx={"years":{}}
assert p.next_year(cfg,idx) is None
cfg["events"].append({"event":"promote","id":"a"})
assert p.target_start(cfg)==2021 and p.next_year(cfg,idx)==2021
cfg["events"].extend([{"event":"rollback","id":"R0"},{"event":"promote","id":"a"}])
assert p.adopted_count(cfg)==1
idx["years"]["2020"]={"raceCount":3456,"files":["x"]}
assert not p.verified_years(idx)
idx["years"]["2021"]={"raceCount":3456,"files":["y"]}
assert p.verified_years(idx)==[2021,2020] and p.next_year(cfg,idx) is None
cfg["events"].append({"event":"promote","id":"b"})
assert p.target_start(cfg)==2020 and p.next_year(cfg,idx) is None
idx["years"].pop("2020")
assert p.next_year(cfg,idx)==2020
assert len(all_dates(2020))==366 and len(all_dates(2021))==365
calendar={d.isoformat():[] for d in all_dates(2021)}
with patch.dict(p.COUNTS,{2021:1}):
    calendar["2021-01-05"]=["202101010101"]
    assert validate_calendar(calendar,2021)==1
    calendar["2021-01-06"]=["202101010101"]
    try:validate_calendar(calendar,2021)
    except ValueError:pass
    else:raise AssertionError("duplicate race accepted")
print("PASS adoption count, contiguous verified years, exact annual coverage")
