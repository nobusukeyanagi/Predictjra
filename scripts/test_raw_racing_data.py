"""Raw facts and strictly earlier-date feature checks."""
import raw_racing_data as raw
from raw_racing_research import features
race={"raceId":"202601010101","horseNames":{"1":"馬A","2":"馬B","3":"馬C"},"horseCount":3,"result":{"places":[[1],[2],[3]]}}
rows=raw.normalize([{"race_id":race["raceId"],"date":"2026-01-01","horse_number":n,"horse_name":name,"finish_position":n,"horse_id":100+n} for n,name in enumerate(["馬A","馬B","馬C"],1)])
assert raw.validate(rows,race,"2026-01-01")==rows
assert raw.missing(rows,race)["time"]==3
r={};raw.merge(r,rows,"archive")
extra={k:dict(v,time="1:23.4") for k,v in rows.items()}
raw.merge(r,extra,"second")
assert r["rows"]["1"]["time"]=="1:23.4" and len(r["sources"])==2
raw.merge(r,{"1":dict(extra["1"],time="1:24.0")},"third")
assert "1:time" in r["conflicts"] and r["rows"]["1"]["time"]=="1:23.4"
f=features("2026-01-02",race,{"no":1,"name":"馬A"},{"馬A":[r["rows"]["1"]]})
assert len(f)==82 and f[6]==1
try:features("2026-01-01",race,{"no":1,"name":"馬A"},{"馬A":[r["rows"]["1"]]})
except AssertionError:pass
else:raise AssertionError("same-day result leaked")
print("PASS raw result reconciliation, coverage and strictly past features")
