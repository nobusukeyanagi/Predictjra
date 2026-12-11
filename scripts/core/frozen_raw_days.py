"""One reader for frozen chronological raw racing inputs."""
import gzip
import json
import re
import subprocess
from datetime import date


def reader(root, commit):
    if not re.fullmatch(r"[a-f0-9]{40}", str(commit)):
        raise ValueError("Invalid raw source revision")
    def read_day(day):
        date.fromisoformat(day)
        rel=f"data/history_cache/raw_racing/days/{day[:4]}/{day}.json.gz"
        p=subprocess.run(["git","show",commit+":"+rel],cwd=root,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
        if p.returncode==0:
            return json.loads(gzip.decompress(p.stdout))
        if int(day[:4])<2022:
            import raw_racing_data as facts
            rel=f"data/history_cache/research_extension/{day[:4]}/pairs/{day}.json"
            p=subprocess.run(["git","show",commit+":"+rel],cwd=root,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
            if p.returncode==0:
                return {rid:{"rows":facts.csv_rows(pair["result"]),"sources":[pair["source"]]}
                        for rid,pair in json.loads(p.stdout).items()}
        return {}
    return read_day
