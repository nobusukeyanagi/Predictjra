"""Generate a Discord notification only for a committed, newly promoted theory."""
import argparse
import json
import math
import os
from pathlib import Path

STORE = Path(__file__).resolve().parents[1] / "data/history_cache/continuous_lab"
URL = "https://nobusukeyanagi.github.io/predictjra/logic-lab.html"

def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))

def new_adoption(store, round_no):
    store = Path(store)
    decision = read(store/"promotion"/"decisions"/f"{round_no}.json")
    if decision.get("round") != round_no:
        raise ValueError("wrong adoption decision round")
    if decision.get("status") != "promoted":
        return None
    production = read(store/"promotion"/"production.json")
    matches = [event for event in production["events"]
               if event.get("event") == "promote"
               and event.get("id") == decision.get("id")
               and event.get("reason", {}).get("round") == round_no
               and event.get("reason", {}).get("sourceCommit") == decision.get("sourceCommit")]
    if len(matches) != 1:
        raise ValueError("new promotion event not found in committed production")
    event = matches[0]
    if not event.get("eventId") or not event.get("effectiveDate"):
        raise ValueError("incomplete promotion event")
    report = read(store/"rounds"/str(round_no)/"report.json")
    plan = read(store/"rounds"/str(round_no)/"plan.json")
    if report.get("round") != round_no or report.get("sourceCommit") != decision["sourceCommit"] or report.get("productionPromoted") is not True or report.get("champion",{}).get("id") != decision["id"]:
        raise ValueError("committed report and adoption decision disagree")
    numbers = list(plan["specs"])
    if numbers.count(decision["id"]) != 1:
        raise ValueError("adopted theory is missing from numbered plan")
    hist = decision.get("historical") or {}
    if hist.get("passed") is not True:
        raise ValueError("adoption must pass historical gate")
    scores = [hist.get("researchScore"), hist.get("checkScore")]
    if any(not isinstance(x,(float,int)) or not math.isfinite(x) for x in scores):
        raise ValueError("invalid adopted theory scores")
    return {"eventId":event["eventId"],"number":f"R{round_no}-{numbers.index(decision['id'])+1:02d}",
            "research":scores[0],"check":scores[1]}

def format_adoption(item):
    return ("🏇JRA予想理論が採用されました🎉\n"
            f"**理論番号 {item['number']}**\n"
            f"**研究評価 {item['research']:.2f}**\n"
            f"**判定評価 {item['check']:.2f}**\n"
            + URL)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--round",type=int,required=True)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--store",type=Path,default=STORE)
    args = parser.parse_args()
    item = new_adoption(args.store,args.round)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps({"content":format_adoption(item)} if item else {"send":False},ensure_ascii=False),encoding="utf-8")
    if os.getenv("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"],"a",encoding="utf-8") as out:
            out.write("send="+str(item is not None).lower()+"\n")
            if item:out.write("event_id="+item["eventId"]+"\n")

if __name__ == "__main__":
    main()
