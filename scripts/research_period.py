"""Research extension policy and immutable verified-year registry (stdlib only)."""
import json
from core.policy import BASE_RESEARCH_START
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
REL="data/history_cache/research_extension"
INDEX=REL+"/index.json"
PRODUCTION="data/history_cache/continuous_lab/promotion/production.json"
# JRA official annual race counts: https://www.jra.go.jp/company/about/outline/growth/kyoso/
COUNTS=dict(zip(range(2000,2022),(3451,3448,3452,3451,3452,3446,3453,3453,3452,3453,3454,3453,3454,3454,3451,3454,3454,3455,3454,3452,3456,3456)))
def load(path,default):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else default
def adopted_count(config):
    return len({e["id"] for e in config.get("events",[]) if e.get("event")=="promote"})
def target_start(config):
    return max(min(COUNTS),BASE_RESEARCH_START-adopted_count(config))
def verified_years(index):
    result=[]
    for year in range(BASE_RESEARCH_START-1,min(COUNTS)-1,-1):
        item=index.get("years",{}).get(str(year),{})
        if item.get("raceCount")!=COUNTS[year] or not item.get("files"):break
        result.append(year)
    return result
def next_year(config,index):
    year=BASE_RESEARCH_START-len(verified_years(index))-1
    return year if year>=target_start(config) else None
def registry(root=ROOT):
    return load(root/INDEX,{"years":{}})
def ready_years(root=ROOT):
    return verified_years(registry(root))
def target(root=ROOT):
    return next_year(load(root/PRODUCTION,{"events":[]}),registry(root))
if __name__=="__main__":
    year=target()
    print(year if year is not None else "")
