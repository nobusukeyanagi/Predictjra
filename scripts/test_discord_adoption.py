"""Read-only synthetic checks for adoption notification and non-adoption."""
import json
from tempfile import TemporaryDirectory
from pathlib import Path
from discord_adoption import new_adoption,format_adoption,URL

def put(root,path,value):
    target=root/path
    target.parent.mkdir(parents=True,exist_ok=True)
    target.write_text(json.dumps(value),encoding="utf-8")

with TemporaryDirectory() as tmp:
    root=Path(tmp)
    decision={"round":999,"status":"promoted","id":"winner","sourceCommit":"source",
              "historical":{"passed":True,"researchScore":99.994,"checkScore":88.885}}
    event={"id":"winner","event":"promote","eventId":"event-999","effectiveDate":"2027-01-01",
           "reason":{"round":999,"sourceCommit":"source"}}
    put(root,"promotion/decisions/999.json",decision)
    put(root,"promotion/production.json",{"events":[event]})
    put(root,"rounds/999/report.json",{"round":999,"sourceCommit":"source","productionPromoted":True,
                                      "champion":{"id":"winner"}})
    put(root,"rounds/999/plan.json",{"specs":{"other":{},"winner":{},"later":{}}})
    result=new_adoption(root,999)
    assert result["eventId"]=="event-999" and result["number"]=="R999-02"
    assert format_adoption(result)==("🏇JRA予想理論が採用されました🎉\n"
      "**理論番号 R999-02**\n**研究評価 99.99**\n**判定評価 88.89**\n"+URL)
    put(root,"promotion/decisions/999.json",{**decision,"status":"not_qualified"})
    assert new_adoption(root,999) is None
    put(root,"promotion/decisions/999.json",decision)
    put(root,"promotion/production.json",{"events":[]})
    try:new_adoption(root,999)
    except ValueError:pass
    else:raise AssertionError("missing committed event accepted")
    put(root,"promotion/production.json",{"events":[event]})
    put(root,"rounds/999/report.json",{"round":999,"sourceCommit":"source","productionPromoted":False,"champion":{"id":"winner"}})
    try:new_adoption(root,999)
    except ValueError:pass
    else:raise AssertionError("uncommitted promotion accepted")
print("PASS adoption Discord notification formatting and committed-event guard")
