"""Research extension policy and immutable verified-year registry (stdlib only)."""
import json
from core.policy import BASE_RESEARCH_START
from core.json_io import read_json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
REL="data/history_cache/research_extension"
INDEX=REL+"/index.json"
PRODUCTION="data/history_cache/continuous_lab/promotion/production.json"
# JRA official annual race counts: https://www.jra.go.jp/company/about/outline/growth/kyoso/
COUNTS=dict(zip(range(2000,2022),(3451,3448,3452,3451,3452,3446,3453,3453,3452,3453,3454,3453,3454,3454,3451,3454,3454,3455,3454,3452,3456,3456)))
def load(path,default):
    return read_json(path,default)
def adopted_count(config):
    return len({e["id"] for e in config.get("events",[]) if e.get("event")=="promote"})
FIXED_START=2020
COVERAGE_THRESHOLD=0.98
EXTENSION_YEARS=(2020,2021)

def target_start(config=None):
    return FIXED_START
def year_ready(index,year):
    item=index.get("years",{}).get(str(year),{})
    return (item.get("raceCount")==COUNTS[year] and bool(item.get("files"))
            and int(item.get("completeRaces",0))*100>=98*COUNTS[year])

def verified_years(index):
    # Activate both years together. No partial 2021-only period.
    if index.get("fixedStart")!=FIXED_START or not index.get("activatedAt"):
        return []
    return list(reversed(EXTENSION_YEARS)) if all(year_ready(index,y) for y in EXTENSION_YEARS) else []

def next_year(config,index):
    return None if verified_years(index) else next((y for y in EXTENSION_YEARS if not year_ready(index,y)),FIXED_START)

def activation_deferred(root=ROOT):
    """Operational hold: collect facts, but do not activate a new research period."""
    config=load(root/"scripts/research_maintenance.json",{})
    return config.get("deferExtensionActivation") is True

def registry(root=ROOT):
    return load(root/INDEX,{"years":{}})
def ready_years(root=ROOT):
    return verified_years(registry(root))
def target(root=ROOT):
    return next_year(load(root/PRODUCTION,{"events":[]}),registry(root))
if __name__=="__main__":
    print("2020 2021" if not ready_years() else "")
