"""Bounded race-class enrichment; independent of prediction and research facts."""
import argparse
import hashlib
import json
import re
import time
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.request import urlopen
from core.http_io import fetch_html, fetch_public_json
from core.json_io import read_json

ROOT = Path(__file__).resolve().parents[1]
STORE = ROOT / "data/history_cache/race_grades"
CODES = {"新","未","1勝","2勝","3勝","OP","L","GI","GII","GIII","JGI","JGII","JGIII"}
URL = "https://sports.yahoo.co.jp/keiba/race/list/"

def grade(text):
    text = unicodedata.normalize("NFKC", str(text or "")).upper().strip()
    if text in CODES:
        return text
    g = re.search(r"(?:J[・.\s-]*)?G(?:III|II|I|[123])(?![I123A-Z])", text)
    if g:
        return re.sub(r"[・.\s-]", "", g[0]).replace("1","I").replace("2","II").replace("3","III")
    if re.search(r"リステッド|\(L\)|(?:^|\s)L(?:\s|$)",text):
        return "L"
    if "新馬" in text or "メイクデビュー" in text:
        return "新"
    if "未勝利" in text:
        return "未"
    m = re.search(r"([123])勝",text)
    if m:
        return m[1]+"勝"
    for amount, code in (("1600","3勝"),("1000","2勝"),("500","1勝")):
        if re.search(amount+r"万(?:円)?(?:以下|下)",text):
            return code
    if re.search(r"オープン|(?:^|[^A-Z])OP(?:[^A-Z]|$)",text):
        return "OP"
    return None

def known(race):
    detail = (race.get("modelMeta") or {}).get("indexDetail") or {}
    cond = detail.get("raceConditions") or {}
    # Preserve explicit short codes even when surrounding text has no class.
    # A specific graded/listed designation takes precedence over generic open class.
    explicit = [grade(v) for v in (
        race.get("raceGrade"),race.get("grade"),cond.get("grade"),
        race.get("raceClass"),cond.get("raceClass"),race.get("classHint"),
        race.get("predictionDisabledReason")
    )]
    named = grade(" ".join(str(v) for v in (race.get("raceName"),detail.get("title")) if v))
    codes = [c for c in [*explicit, named] if c]
    specific = {c for c in codes if c.startswith(("G","JG")) or c == "L"}
    if len(specific) == 1:
        return next(iter(specific))
    if len(specific) > 1 or len(set(codes)) > 1:
        return None
    return codes[0] if codes else None

def verified_grade(record, day):
    if isinstance(record,dict) and record.get("date")==day and record.get("grade") in CODES:
        return record["grade"]
    return None

def load(path, default):
    return read_json(path,default)

def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":"))+"\n",encoding="utf-8")
    tmp.replace(path)

def stored():
    records = {}
    for p in sorted(STORE.glob("20??.json")):
        records.update(load(p,{}))
    return records

class RaceRows(HTMLParser):
    """Read only the race-name cell linked to the exact ten-digit provider ID."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.cell = None
        self.cells = []
    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("td","th"):
            self.cell = {"text":[],"ids":set()}
        if self.cell is None:
            return
        if tag == "a":
            m = re.search(r"/keiba/race/(?:index|result|denma|odds)/(\d{10})(?:[/?#]|$)",a.get("href",""))
            if m:
                self.cell["ids"].add(m[1])
        if tag == "img":
            self.cell["text"].append(a.get("alt",""))
        # Some grade badges expose a title rather than visible text.
        if a.get("title"):
            self.cell["text"].append(a["title"])
    def handle_data(self, data):
        if self.cell is not None:
            self.cell["text"].append(data)
    def handle_endtag(self, tag):
        if tag in ("td","th") and self.cell is not None:
            self.cells.append(self.cell)
            self.cell = None

def parse(html, prefix, expected_date):
    p = RaceRows()
    p.feed(html)
    # Verify the displayed meeting date before trusting IDs.
    day = datetime.fromisoformat(expected_date)
    date_pattern = rf"{day.year}年\s*0?{day.month}月\s*0?{day.day}日"
    if not re.search(date_pattern, unicodedata.normalize("NFKC",re.sub(r"<[^>]+>","",html))):
        return {}
    out = {}
    conflicts = set()
    for cell in p.cells:
        if len(cell["ids"]) != 1:
            continue
        rid = next(iter(cell["ids"]))
        if not rid.startswith(prefix) or not 1 <= int(rid[-2:]) <= 12:
            continue
        text = " ".join(cell["text"])
        g = grade(text)
        if not g:
            continue
        full = str(day.year)[:2]+rid
        if full in out and out[full] != g:
            conflicts.add(full)
        out[full] = g
    return {rid:g for rid,g in out.items() if rid not in conflicts}

def fetch(prefix, day):
    url = URL+prefix
    return parse(fetch_html(url,timeout=8,limit=3_000_000,opener=urlopen),prefix,day),url

def races():
    files = [ROOT/"data/races.json",*sorted((ROOT/"data/history_years").glob("????-??.json"))]
    out = {}
    for path in files:
        for day in load(path,{"days":[]})["days"]:
            for race in day["races"]:
                rid = str(race.get("raceId",""))
                if re.fullmatch(r"\d{12}",rid) and rid[:4] == day["date"][:4]:
                    out[rid] = (day["date"],race)
    # Also acquire class for any older year admitted to the research period.
    from core.race_data_coverage import expected_days
    for day,entries in expected_days(ROOT).items():
        for race in entries:
            rid=str(race.get("raceId",""))
            if re.fullmatch(r"\d{12}",rid) and rid[:4]==day[:4]:
                out.setdefault(rid,(day,race))
    return out

def grade_revision(records=None):
    if records is None:
        records = stored()
    return hashlib.sha256(json.dumps(records,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).hexdigest()

def needs_publication():
    try:
        url = "https://nobusukeyanagi.github.io/predictjra/data/race_lists/catalogue.json"
        return fetch_public_json(url,timeout=10,opener=urlopen).get("gradeRevision") != grade_revision()
    except Exception as exc:
        print("Grade publication check failed:",str(exc)[:200],flush=True)
        return True

def meeting_outcome(wanted,found,error=None):
    if error:
        return "fetch_error"
    matched=set(wanted)&set(found)
    if not found:
        return "parse_empty"
    if not matched:
        return "no_missing_match"
    return "complete" if matched==set(wanted) else "partial"

def compare_grade(official,verified,existing):
    """Specific official evidence outranks generic class; report disagreements."""
    resolved=official or verified or existing
    disagreements=[]
    for source,value in (("official",official),("verified",verified),("existing",existing)):
        if value and value!=resolved:
            if value=="OP" and resolved in {"L","GI","GII","GIII","JGI","JGII","JGIII"}:
                continue
            disagreements.append({"source":source,"grade":value})
    return resolved,disagreements

def collect(limit, seconds):
    all_races = races()
    records = stored()
    attempts = load(STORE/"attempts.json",{})
    diagnostics = load(STORE/"diagnostics.json",{"version":1,"totals":{},"meetings":{}})
    totals = Counter(diagnostics.get("totals",{}))
    detail = diagnostics.setdefault("meetings",{})
    meetings = defaultdict(list)
    for rid,(day,race) in all_races.items():
        if not verified_grade(records.get(rid),day) and not known(race):
            meetings[(day,rid[2:10])].append(rid)
    now = time.time()
    queue = [(day,prefix) for day,prefix in meetings if now-float(attempts.get(prefix,0))>=21600]
    queue.sort(key=lambda k:(float(attempts.get(k[1],0)),-int(k[0].replace("-",""))))
    deadline = time.monotonic()+seconds
    changed = set()
    for day,prefix in queue[:limit]:
        if time.monotonic()>=deadline:
            break
        found={};error=None
        try:
            found,url = fetch(prefix,day)
            for rid,g in found.items():
                if rid in all_races and all_races[rid][0]==day and not verified_grade(records.get(rid),day):
                    records[rid]={"grade":g,"source":url,"date":day}
                    changed.add(rid[:4])
            print("MEETING",day,prefix,len(found),flush=True)
        except Exception as exc:
            error=str(exc)[:200]
            print("RETRY",day,prefix,error,flush=True)
        status=meeting_outcome(meetings[(day,prefix)],found,error)
        totals[status]+=1
        totals["requests"]+=1
        totals["resolvedMissing"]+=len(set(meetings[(day,prefix)])&set(found))
        detail[prefix]={"date":day,"status":status,"wanted":len(meetings[(day,prefix)]),"parsed":len(found),"resolved":len(set(meetings[(day,prefix)])&set(found)),**({"error":error} if error else {})}
        if status=="parse_empty":
            print("::warning::Grade source returned no identifiable races: "+prefix,flush=True)
        attempts[prefix]=int(time.time())
        time.sleep(.6)
    for year in changed:
        save(STORE/(year+".json"),{rid:v for rid,v in records.items() if rid.startswith(year)})
    if queue:
        save(STORE/"attempts.json",attempts)
        diagnostics["totals"]=dict(totals)
        save(STORE/"diagnostics.json",diagnostics)
    years=defaultdict(Counter)
    for rid,(day,race) in all_races.items():
        years[day[:4]]["total"]+=1
        years[day[:4]]["known"]+=bool(verified_grade(records.get(rid),day) or known(race))
    coverage={y:{"total":v["total"],"known":v["known"],"missing":v["total"]-v["known"]} for y,v in sorted(years.items())}
    save(STORE/"coverage.json",coverage)
    print("GRADE COVERAGE",json.dumps(coverage,ensure_ascii=False),flush=True)

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--limit",type=int,default=12)
    p.add_argument("--seconds",type=int,default=100)
    p.add_argument('--publication-check',action='store_true')
    p.add_argument('--revision',action='store_true')
    a=p.parse_args()
    if a.revision:
        print(grade_revision())
    elif a.publication_check:
        import contextlib,sys
        with contextlib.redirect_stdout(sys.stderr):
            needed=needs_publication()
        print('true' if needed else 'false')
    else:
        collect(a.limit,a.seconds)
