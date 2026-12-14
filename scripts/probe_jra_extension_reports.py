"""Validate official meeting reports and optionally fill verified track gaps."""
import argparse
import collections
import csv
import hashlib
import io
import json
import re
import subprocess
import tempfile
import time
import unicodedata
from pathlib import Path
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen
from html.parser import HTMLParser

from core.race_data_coverage import csv_rows, missing, clean, integer
from research_period import ROOT, REL
from core.json_io import write_json, read_json
from datetime import datetime, timezone, timedelta

BASE = "https://www.jra.go.jp/datafile/seiseki/report/"
VENUES = ("sapporo", "hakodate", "fukushima", "niigata", "tokyo", "nakayama", "chukyo", "kyoto", "hanshin", "kokura")
NAMES = ("札幌", "函館", "福島", "新潟", "東京", "中山", "中京", "京都", "阪神", "小倉")
HEADER = re.compile(r"(?<!\d)(?:\d{5}\s*)?(\d{1,2})月\s*(\d{1,2})日\s*(晴|曇|小雨|雨|小雪|雪)\s*(不良|稍重|重|良)\s*\([^()\n]{1,24}\)\s*第\s*(\d{1,2})日\s*第\s*(\d{1,2})競走")
COURSE = re.compile(r"\(\s*(障害|障|ダート|芝)(?:\s*[・･]\s*(?:芝|ダート))?\s*[・･右左内外直線→←\s]*\)")
DISTANCE = re.compile(r"(?<![\d,])(\d{1,2},\d{3}|\d{3,4})\s*(?:メートル|m|[\x00-\x1f\ufffd]|$)", re.M)

class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hrefs = set()
    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.hrefs.update(v for k, v in attrs if k == "href" and v)

def download(url, limit):
    target = urlparse(url)
    if target.scheme != "https" or target.netloc != "www.jra.go.jp":
        raise ValueError("nonofficial URL")
    # No repeated retry of an unavailable or restricted source.
    time.sleep(0.5)
    with urlopen(Request(url, headers={"User-Agent":"YSJRA historical data verification"}), timeout=20) as response:
        final = urlparse(response.geturl())
        if final.scheme != "https" or final.netloc != "www.jra.go.jp":
            raise ValueError("unexpected redirect")
        data = response.read(limit+1)
    if len(data) > limit:
        raise ValueError("response exceeds limit")
    return data

def report_links(year, html):
    parser = Links()
    parser.feed(html)
    out = {}
    pattern = re.compile(rf"/datafile/seiseki/report/{year}/{year}-(\d+)({'|'.join(VENUES)})(\d+)\.pdf")
    for href in parser.hrefs:
        url = urljoin(BASE + str(year) + ".html", href)
        u = urlparse(url)
        m = pattern.fullmatch(u.path)
        if u.scheme != "https" or u.netloc != "www.jra.go.jp" or not m:
            continue
        key = (VENUES.index(m[2])+1, int(m[1]), int(m[3]))
        if key in out and out[key] != url:
            raise ValueError("ambiguous meeting link")
        out[key] = url
    return out

def parse_report(text, day, meeting):
    """Accept only unambiguous exact race headers from a linked meeting report."""
    venue, session, meeting_day = meeting
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(r"(?<=[一-龯ァ-ン])\s+(?=[一-龯ァ-ン])", "", text)
    # Require the actual meeting title, not the parenthetical publication code.
    heading = rf"第\s*{session}\s*回\s*{NAMES[venue-1]}\s*競馬\s*第\s*{meeting_day}\s*日"
    if not re.search(heading, text):
        return {}
    _, month, date = map(int, day.split("-"))
    matches = list(HEADER.finditer(text))
    out, rejected = {}, set()
    for i, match in enumerate(matches):
        m, d, weather, condition, md, race = match.groups()
        race = int(race)
        if (int(m), int(d), int(md)) != (month, date, meeting_day) or not 1 <= race <= 12:
            continue
        # Course/distance must appear before weight/prize/record text, not in
        # the race table or historical course record.
        end = matches[i+1].start() if i+1 < len(matches) else len(text)
        block = text[match.end():min(end,match.end()+350)]
        block = re.split(r"負担重量|本\s*賞|コースレコード|中央レコード", block, maxsplit=1)[0]
        courses = list(COURSE.finditer(block))
        if len(courses) != 1:
            continue
        distances = DISTANCE.findall(block[:courses[0].start()])
        if len(distances) != 1:
            continue
        surface = {"障害":"障"}.get(courses[0][1], courses[0][1])
        item = (surface, int(distances[0].replace(",","")), condition, weather)
        if race in out and out[race] != item:
            rejected.add(race)
        out[race] = item
    return {k:v for k,v in out.items() if k not in rejected}

# Some historical PDFs have no usable digit mapping. Identify the race
# independently by its complete runner roster, never by the order of headers.
ROSTER_HEADER = re.compile(r"(?:\d{1,2})?\s*月\s*(?:\d{1,2})?\s*日\s*(晴|曇|小雨|雨|小雪|雪)\s*(不良|稍重|重|良)\s*\(\s*([^()\n]+?)\s*\)\s*第\s*(?:\d{1,2})?\s*日\s*第\s*(?:\d{1,2})?\s*競走")
def compact_name(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC",text))

def roster_facts(text,day,meeting,races):
    venue,session,meeting_day=meeting
    text=unicodedata.normalize("NFKC",text)
    heading=rf"第\s*{session}\s*回\s*{NAMES[venue-1]}\s*競馬\s*第\s*{meeting_day}\s*日"
    if not re.search(heading,text):
        return {}
    rosters={}
    for rid,rows in races:
        if any(r["date"]!=day or r["race_id"]!=rid for r in rows.values()):
            raise ValueError("roster identity mismatch")
        if (int(rid[4:6]),int(rid[6:8]),int(rid[8:10]))!=meeting:
            raise ValueError("roster meeting mismatch")
        names={compact_name(r.get("horse_name","")) for r in rows.values()}
        if "" in names or len(names)!=len(rows) or len(names)<4:
            continue
        if sum(len(n)>=4 for n in names)<4:
            continue
        rosters[rid]=(names,rows)
    # Match complete rosters to the text between exact headers. Require the
    # roster to be unique among all races that day, and reject ambiguous blocks.
    matches=list(ROSTER_HEADER.finditer(text))
    out,rejected={},set()
    for i,m in enumerate(matches):
        weather,condition,place=m.groups()
        if compact_name(place)!=NAMES[venue-1]:
            continue
        block=text[m.end():matches[i+1].start() if i+1<len(matches) else len(text)]
        course_header=block[:350]
        course_header=re.split(r"負担重量|本\s*賞|コースレコード|中央レコード",course_header,maxsplit=1)[0]
        courses=list(COURSE.finditer(course_header))
        if len(courses)!=1:
            continue
        surface={"障害":"障"}.get(courses[0][1],courses[0][1])
        if surface not in ("芝","ダート"):
            continue
        normalized=compact_name(block)
        eligible=[rid for rid,(names,rows) in rosters.items() if all(n in normalized for n in names)]
        if len(eligible)!=1:
            continue
        rid=eligible[0]
        rows=rosters[rid][1]
        surfaces={clean(r.get("surface")) for r in rows.values()}
        if surfaces!={surface}:
            continue
        race=int(rid[-2:])
        # No numeric distance has been read. Preserve that distinction.
        item=(surface,None,condition,weather)
        if race in out and out[race]!=item:
            rejected.add(race)
        out[race]=item
    return {k:v for k,v in out.items() if k not in rejected}

def matching_fact(rows, fact):
    if not rows or not fact:
        return False
    surface, distance, condition, _ = fact
    surfaces = {{"障害":"障","ダ":"ダート"}.get(clean(r.get("surface")),clean(r.get("surface"))) for r in rows.values()}
    distances = {integer(r.get("distance_m")) for r in rows.values()}
    existing = {clean(r.get("track_condition")) for r in rows.values() if clean(r.get("track_condition"))}
    return surfaces == {surface} and (distance is None or distances == {distance}) and (not existing or existing == {condition})

def pdf_text(data, mode="-raw"):
    if not data.startswith(b"%PDF-"):
        raise ValueError("not PDF")
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp)/"report.pdf"
        p.write_bytes(data)
        return subprocess.check_output(["pdftotext",mode,"-enc","UTF-8",str(p),"-"],timeout=30).decode("utf-8",errors="replace")

def scan(year):
    folder = ROOT/REL/str(year)
    calendar = json.loads((folder/"calendar.json").read_text())
    gaps, all_rows, field_counts = collections.defaultdict(list), collections.defaultdict(list), collections.Counter()
    for day, ids in sorted(calendar.items()):
        path = folder/"pairs"/(day+".json")
        pairs = json.loads(path.read_text()) if path.exists() else {}
        for rid in ids:
            if rid not in pairs:
                field_counts["missing_race"] += 1
                continue
            rows = csv_rows(pairs[rid]["result"])
            if any(r["race_id"] != rid or r["date"] != day for r in rows.values()):
                raise ValueError("stored identity mismatch")
            key = (int(rid[4:6]),int(rid[6:8]),int(rid[8:10]))
            all_rows[(day,key)].append((rid,rows))
            miss = missing(rows,{"raceId":rid,"horseCount":len(rows)})
            for field in miss:
                field_counts[field] += 1
            if "track_condition" in miss:
                gaps[(day,key)].append((rid,rows,miss))
    return gaps,all_rows,field_counts

def fill_pair(pair, rid, day, fact, url, digest, meeting):
    """Only fill missing condition; preserve original CSV fields and evidence."""
    rows=csv_rows(pair["result"])
    if any(r["race_id"]!=rid or r["date"]!=day for r in rows.values()):
        raise ValueError("pair identity mismatch")
    if not matching_fact(rows,fact):
        raise ValueError("official report conflicts with stored result")
    if "track_condition" not in missing(rows,{"raceId":rid,"horseCount":len(rows)}):
        return None
    reader=csv.DictReader(io.StringIO(pair["result"].lstrip("\ufeff")))
    fields=list(reader.fieldnames or [])
    if "track_condition" not in fields:
        fields.append("track_condition")
    records=list(reader)
    if not records or any(None in row for row in records):
        raise ValueError("malformed result CSV")
    for row in records:
        if not clean(row.get("track_condition")):
            row["track_condition"]=fact[2]
    stream=io.StringIO()
    writer=csv.DictWriter(stream,fieldnames=fields,lineterminator="\n")
    writer.writeheader()
    writer.writerows(records)
    result=stream.getvalue()
    after=csv_rows(result)
    if set(after)!=set(rows) or any(
        after[n][k]!=v for n,r in rows.items() for k,v in r.items() if k!="track_condition" or v
    ):
        raise ValueError("official patch changed existing data")
    if "track_condition" in missing(after,{"raceId":rid,"horseCount":len(after)}):
        raise ValueError("incomplete condition patch")
    evidence={"source":url,"sha256":digest,"date":day,"raceId":rid,
              "meeting":list(meeting),"surface":fact[0],"distance":fact[1],
              "condition":fact[2],"method":"full-roster" if fact[1] is None else "numeric-header",
              "rosterSha256":hashlib.sha256("\n".join(sorted(compact_name(r["horse_name"]) for r in rows.values())).encode()).hexdigest()}
    return {**pair,"result":result,"trackConditionEvidence":evidence}

def probe(year, max_reports, *, apply=False, deadline=None):
    gaps, all_rows, fields = scan(year)
    print("GAPS",year,json.dumps(dict(fields),ensure_ascii=False),flush=True)
    links = report_links(year,download(BASE+str(year)+".html",3_000_000).decode("utf-8",errors="replace"))
    if not links:
        raise ValueError("official index returned no meeting links")
    folder=ROOT/REL/str(year)
    attempts_path=folder/"official_report_attempts.json"
    attempts=read_json(attempts_path,{}) if apply else {}
    counts=collections.Counter()
    counts["meetingsWithTrackGaps"]=len(gaps)
    counts["racesWithTrackGaps"]=sum(map(len,gaps.values()))
    # Largest potential gains first.
    for (day,key), races in sorted(gaps.items(),key=lambda x:(-len(x[1]),x[0])):
        if counts["reportsAttempted"]>=max_reports or (deadline is not None and time.monotonic()>=deadline):
            break
        url=links.get(key)
        if not url:
            counts["unlinked"]+=1
            continue
        try:
            if apply and url in attempts and datetime.fromisoformat(attempts[url])+timedelta(hours=6)>datetime.now(timezone.utc):
                continue
        except (ValueError,TypeError):
            pass
        counts["reportsAttempted"]+=1
        if apply:
            attempts[url]=datetime.now(timezone.utc).isoformat()
            write_json(attempts_path,attempts)
        try:
            data=download(url,20_000_000)
            raw_text=pdf_text(data)
            facts=parse_report(raw_text,day,key)
            roster=roster_facts(raw_text,day,key,all_rows[(day,key)])
            # Cross-check independent paths where both succeed.
            for race,fact in roster.items():
                if race in facts and facts[race][0]!=fact[0] or race in facts and facts[race][2:]!=fact[2:]:
                    raise ValueError("numeric and roster extraction disagree")
                facts.setdefault(race,fact)
            if not facts:
                layout=pdf_text(data,"-layout")
                facts=parse_report(layout,day,key)
                # One bounded diagnostic per year, including only race headers.
                if not counts["reportsRead"]:
                    for mode, text in (("raw",raw_text),("layout",layout)):
                        normalized=unicodedata.normalize("NFKC",text)
                        print("PDF DIAGNOSTIC",mode,"head",repr(normalized[:400]),flush=True)
                        lines=[line for line in normalized.splitlines() if re.search(r"競走|競馬|月.{0,5}日|発走|ダート",line)]
                        for line in lines[:8]:
                            print("PDF HEADER",mode,repr(line[:180]),flush=True)
        except Exception as exc:
            counts["fetchOrParseError"]+=1
            print("REPORT FAILED",day,key,str(exc)[:200],flush=True)
            if any(w in str(exc) for w in ("403","429")):
                print("Access restricted; stop official probe",flush=True)
                break
            continue
        counts["reportsRead"]+=1
        counts["headersParsed"]+=len(facts)
        # Compare with all existing known conditions in this same meeting.
        # Never count a potential fill from a meeting with conflicting evidence.
        conflict=False
        for rid,rows in all_rows[(day,key)]:
            fact=facts.get(int(rid[-2:]))
            if fact and not matching_fact(rows,fact):
                conflict=True
                counts["existingConflicts"]+=1
        if conflict:
            continue
        path=folder/"pairs"/(day+".json")
        pairs=read_json(path,{}) if apply else None
        patched=0
        for rid,rows,miss in races:
            fact=facts.get(int(rid[-2:]))
            if matching_fact(rows,fact):
                counts["fillableTrackRaces"]+=1
                if set(miss)=={"track_condition"}:
                    counts["potentiallyCompleteRaces"]+=1
                if apply:
                    updated=fill_pair(pairs[rid],rid,day,fact,url,hashlib.sha256(data).hexdigest(),key)
                    if updated is not None:
                        pairs[rid]=updated
                        patched+=1
        if patched:
            write_json(path,pairs)
            counts["appliedRaces"]+=patched
        print("REPORT",day,key,"headers",len(facts),"target gaps",len(races),"cumulative",dict(counts),flush=True)
    print("OFFICIAL PROBE",year,json.dumps(dict(counts)),flush=True)
    return counts

def self_test():
    day="2020-12-20"; key=(7,3,6)
    sample="第3回 中京競馬 第6日\n3506612月20日 晴良 (2中京3) 第6日 第6競走 2歳新馬 1,800\x02\n発走12時45分 (ダート・左)\n負担重量は馬齢重量"
    fact=("ダート",1800,"良","晴")
    assert parse_report(sample,day,key)=={6:fact}
    assert not parse_report(sample,"2020-12-21",key)
    assert not parse_report(sample,day,(7,2,6))
    rows={"6":{"surface":"ダート","distance_m":"1800","track_condition":""}}
    assert matching_fact(rows,fact)
    assert not matching_fact(rows,("芝",1800,"良","晴"))
    assert not matching_fact({"6":{**rows["6"],"track_condition":"重"}},fact)
    assert report_links(2020,'<a href="2020/2020-3chukyo6.pdf">x</a>') == {key:BASE+"2020/2020-3chukyo6.pdf"}
    assert not report_links(2020,'<a href="https://example.com/datafile/seiseki/report/2020/2020-3chukyo6.pdf">x</a>')
    names=["タイセイアーメット","サムハンター","テーオーシリウス","ミッキーヌチバナ"]
    rid="202007030606"
    roster_rows={str(i):{"race_id":rid,"date":day,"surface":"ダート","horse_name":n} for i,n in enumerate(names,1)}
    broken="第3回 中京競馬 第6日\n月 日 晴 良 ( 中京 ) 第 日 第 競走\n発走 時 分 (ダート ・ 左)\n負担重量は馬齢重量\n"+"\n".join(names)
    assert roster_facts(broken,day,key,[(rid,roster_rows)])=={6:("ダート",None,"良","晴")}
    assert not roster_facts(broken.replace(names[0],""),day,key,[(rid,roster_rows)])
    assert not roster_facts(broken,day,key,[(rid,{**roster_rows,"5":{"race_id":rid,"date":day,"surface":"ダート","horse_name":"別の馬"}})])
    row_fields=["race_id","date","surface","distance_m","horse_number","horse_name","finish_position","track_condition"]
    buf=io.StringIO()
    writer=csv.DictWriter(buf,fieldnames=row_fields)
    writer.writeheader()
    writer.writerow({"race_id":rid,"date":day,"surface":"ダート","distance_m":"1800","horse_number":"1","horse_name":names[0],"finish_position":"1"})
    pair={"result":buf.getvalue(),"payout":"unchanged","source":"original"}
    result=fill_pair(pair,rid,day,("ダート",None,"良","晴"),BASE+"2020/2020-3chukyo6.pdf","fixture",key)
    assert csv_rows(result["result"])["1"]["track_condition"]=="良"
    assert result["payout"]==pair["payout"] and result["source"]==pair["source"]
    assert result["trackConditionEvidence"]["method"]=="full-roster"
    assert fill_pair(result,rid,day,("ダート",None,"良","晴"),BASE,"fixture",key) is None
    print("PASS conservative official report identity and matching")

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--max-reports",type=int,default=12)
    p.add_argument("--self-test-only",action="store_true")
    args=p.parse_args()
    self_test()
    if not args.self_test_only:
        for year in (2020,2021):
            probe(year,max(0,min(args.max_reports,40)))
