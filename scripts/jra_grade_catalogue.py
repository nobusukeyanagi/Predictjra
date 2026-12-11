"""Optional official grade catalogue for named JRA graded races.

Only exact date, venue, and normalized name matches are used. Missing or
unavailable sources never block publication or guess a grade.
"""
import json
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.request import Request, urlopen

CACHE = Path(".ci-grade-cache")
VENUES = {"札幌","函館","福島","新潟","東京","中山","中京","京都","阪神","小倉"}
GRADE_RE = re.compile(r"^(J[・.\s-]*)?G(III|II|I|[123])(?![I123A-Z])", re.I)

def norm(s):
    s = unicodedata.normalize("NFKC", str(s or "")).upper()
    s = re.sub(r"第\d+回", "", s)
    s = re.sub(r"\s+", "", s)
    s = s.replace("ステークス", "S").replace("カップ", "C")
    return s

class Rows(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows = []
        self.row = None
        self.cell = None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell = []
        elif tag == "img" and self.cell is not None:
            self.cell.append(dict(attrs).get("alt", ""))

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.cell is not None and self.row is not None:
            self.row.append("".join(self.cell).strip())
            self.cell = None
        elif tag == "tr" and self.row is not None:
            self.rows.append(self.row)
            self.row = None
            self.cell = None

def parse_year(html, year):
    parser = Rows()
    parser.feed(html)
    entries = {}
    last_day = None
    for row in parser.rows:
        for i, cell in enumerate(row):
            venue = norm(cell)
            if venue not in VENUES or i < 1:
                continue
            previous = norm(row[i-1])
            grade = GRADE_RE.match(previous)
            if not grade:
                continue
            for value in row[:i-1]:
                match = re.search(r"(\d{1,2})月(\d{1,2})日", norm(value))
                if match:
                    try:
                        last_day = date(year, int(match[1]), int(match[2])).isoformat()
                    except ValueError:
                        last_day = None
                    break
            if not last_day:
                continue
            code = ("J" if grade[1] else "") + "G" + {"1":"I","2":"II","3":"III"}.get(grade[2],grade[2])
            name = norm(previous[grade.end():])
            if name:
                entries["|".join((last_day,venue,name))] = code
    return entries

def load_year(year):
    cache = CACHE / f"{year}.json"
    try:
        cached = json.loads(cache.read_text(encoding="utf-8"))
        existing = cached.get("entries", {}) if isinstance(cached, dict) and "entries" in cached else cached
        if not isinstance(existing, dict):
            existing = {}
        fetched = cached.get("fetchedAt", "") if isinstance(cached,dict) else ""
        age = (datetime.now(timezone.utc)-datetime.fromisoformat(fetched)).total_seconds() if fetched else float("inf")
        if len(existing) >= 100 and (year < date.today().year or age < 86400):
            return existing
    except (OSError, ValueError, TypeError):
        existing = {}
    try:
        url = f"https://www.jra.go.jp/datafile/seiseki/replay/{year}/jyusyo.html"
        with urlopen(Request(url, headers={"User-Agent":"Mozilla/5.0"}),timeout=5) as response:
            raw = response.read(2_000_000)
            charset = response.headers.get_content_charset()
        html = raw.decode(charset or ("utf-8" if b"utf-8" in raw[:2000].lower() else "cp932"),errors="replace")
        entries = parse_year(html,year)
        if len(entries) >= 100:
            CACHE.mkdir(parents=True,exist_ok=True)
            # Keep prior verified entries when a source returns an incomplete year.
            entries = {**existing, **entries}
            cache.write_text(json.dumps({"fetchedAt":datetime.now(timezone.utc).isoformat(),"entries":entries},ensure_ascii=False),encoding="utf-8")
        print(f"Official grade catalogue {year}: {len(entries)} matches")
        return {**existing, **entries}
    except Exception as exc:
        print(f"Official grade catalogue {year} unavailable: {exc}")
        return existing

def catalogue(years):
    with ThreadPoolExecutor(max_workers=5) as pool:
        parts = pool.map(load_year, sorted(set(years)))
        return {key:value for part in parts for key,value in part.items()}

def lookup(entries, day, race):
    key = "|".join((day,norm(race.get("venue")),norm(race.get("raceName"))))
    return entries.get(key)
