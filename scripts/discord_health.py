"""Operational Discord alert formatting, independent of monitoring decisions."""
import argparse
import json
from pathlib import Path
URL="https://nobusukeyanagi.github.io/predictjra/logic-lab.html"

def format_health(alerts,repository):
    if not alerts:raise ValueError("empty monitoring alert")
    if not repository or "/" not in repository:raise ValueError("invalid repository")
    return ("🏇JRA予想研究が正常に稼働していません⚠️\n"
            + "\n".join(a["message"] for a in alerts) + "\n"
            + URL + "\nhttps://github.com/" + repository + "/actions")

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--report",type=Path,required=True)
    p.add_argument("--repository",required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    report=json.loads(a.report.read_text(encoding="utf-8"))
    a.output.write_text(json.dumps({"content":format_health(report["alerts"],a.repository)},ensure_ascii=False),encoding="utf-8")

if __name__=="__main__":main()
