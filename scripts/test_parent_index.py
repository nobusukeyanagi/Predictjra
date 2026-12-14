"""Incremental index must reproduce full ordered replay and survive updates."""
import sqlite3
from core.parent_index import ParentIndex, reduce_events
from core.research_generation import select_nine_parents

def item(key,score,category="selection-evolve",**kw):
    return {"id":key,"spec":{"family":"index","key":key},"score":score,"category":category,**kw}

a=item("a",90,snapshot="s")
b=item("b",89,"selection-explore",snapshot="s",temporal={"score":88})
c=item("c",91,snapshot="t")
reports={"r1":{"a":[("record",a),("gap",("s",5))],"b":[("record",b)]},
         "r2":{"a":[("record",{**a,"temporal":{"score":85}}),("gap",("s",8))],"c":[("record",c)]}}
calls=[]
def read(p):
    calls.append(p);return reports[p]
with sqlite3.connect(":memory:") as db:
    index=ParentIndex(db,[2022,2023,2024])
    assert index.sync({"r1":"1","r2":"2"},read)["affected"]==3
    assert calls==["r1","r2"]
    assert index.sync({"r1":"1","r2":"2"},read)["newOrChanged"]==0
    assert calls==["r1","r2"]
    pools,explore=index.candidates({}, {},lambda s:s["key"])
    assert [e["id"] for e in pools["selection"]]==["c","a","b"]
    assert pools["selection"][1]["neighborGap"]==8
    assert explore["selection"]["id"]=="b"
    saved={"selection":[{**a,"temporal":{"score":86},"neighborGap":10}]}
    actual,_=index.candidates(saved,{},lambda s:s["key"])
    expected,_=reduce_events(reports["r1"]["a"]+reports["r2"]["a"],saved["selection"][0])
    assert actual["selection"][1]==expected
    assert select_nine_parents(pools["selection"],lambda s:s["key"],presorted=True)==select_nine_parents(pools["selection"],lambda s:s["key"])
    reports["r3"]={"a":[("record",item("a",95,snapshot="u"))]}
    assert index.sync({"r1":"1","r2":"2","r3":"3"},read)["newOrChanged"]==1
    assert calls==["r1","r2","r3"]
    assert index.candidates({}, {},lambda s:s["key"])[0]["selection"][0]["score"]==95
    assert index.sync({"r1":"1","r2":"2"},read)["removed"]==1
    assert index.candidates({}, {},lambda s:s["key"])[0]==pools
    reports["r1"]={"b":[("record",item("b",99,"selection-explore"))]}
    assert index.sync({"r1":"4","r2":"2"},read)["newOrChanged"]==1
    assert index.candidates({}, {},lambda s:s["key"])[0]["selection"][0]["score"]==99
    assert ParentIndex(db,[2020,2021,2022,2023,2024]).candidates({}, {},lambda s:s["key"])[0]=={"selection":[],"index":[]}
print("PASS incremental parent index, exact replay, ranking, cache hits, changes, removal and period reset")
