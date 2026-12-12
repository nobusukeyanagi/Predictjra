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
