"""Check the exact historical comparison scope without production writes."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import historical_best as h

years=[2020,2021,2022,2023,2024]
def report(n,ys,r,v,t):
    return {"round":n,"developmentYears":ys,"checkYears":[2025],
            "ranked":[{"id":str(n),"score":r,"v":v,"t":t}]}
reports={176:report(176,[2022,2023,2024],200,200,200),
         201:report(201,years,90,70,80),202:report(202,years,85,95,89),
         203:report(203,years,87,90,92),204:report(204,[2022,2023,2024],300,300,300)}
def read(p):
    n=int(p.parent.name)
    return reports[n] if p.name=="report.json" else {"round":n,"specs":{str(n):{}}}
def compact(item,number):
    return {"theoryNumber":number,"score":item["score"],"t":item["t"],"yearly":{"2025":item["v"]}}
def total(c,base=None):
    return c["t"] if base is not None else c["yearly"]["2025"]
data={"history":[{"round":n} for n in reports],"comparison":{"researchYears":years}}
with TemporaryDirectory() as td, patch.object(h,"load",read),patch.object(h,"compact",compact),patch.object(h,"baselines",return_value={}),patch.object(h,"total_score",total),patch.object(h,"ranked_for_research",lambda r:r["ranked"]):
    h.apply(data,Path(td))
assert [data["comparison"][k]["round"] for k in h.METRICS]==[201,202,203]
assert data["comparison"]["historicalBestStartRound"]==201
print("PASS R201+ same research period scope for all three historical metrics")
