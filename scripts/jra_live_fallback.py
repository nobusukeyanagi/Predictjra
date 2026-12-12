"""Official JRA mobile card/result fallback; use published link tokens only."""
from __future__ import annotations
import math
import re
import unicodedata
from html import unescape
from urllib.parse import unquote
from datetime import date
from bs4 import BeautifulSoup

# Verified public JRA links for the affected weekend. Links inside these pages
# provide the remaining exact race URLs, without guessing checksum tokens.
SEEDS = {
    "20261212": (
        # Exact result links verified individually against JRA official navigation.
        "sw01sde0106202605030120261212/80",
        "sw01sde0106202605030220261212/35",
        "sw01sde0106202605030320261212/EA",
        "sw01sde0106202605030420261212/9F",
        "sw01sde0106202605030520261212/54",
        "sw01sde0106202605030620261212/09",
        "sw01sde0106202605030720261212/BE",
        "sw01sde0106202605030820261212/73",
        "sw01sde0106202605030920261212/28",
        "sw01sde0106202605031020261212/1D",
        "sw01sde0106202605031120261212/D2",
        "sw01sde0106202605031220261212/87",
        "sw01sde1007202604030120261212/78",
        "sw01sde1007202604030220261212/2D",
        "sw01sde1007202604030320261212/E2",
        "sw01sde1007202604030420261212/97",
        "sw01sde1007202604030520261212/4C",
        "sw01sde1007202604030620261212/01",
        "sw01sde1007202604030820261212/6B",
        "sw01sde1007202604030920261212/20",
        "sw01sde1007202604031020261212/15",
        "sw01sde1007202604031120261212/CA",
        "sw01sde1007202604031220261212/7F",
        "sw01sde1009202605030120261212/3D",
        "sw01sde1009202605030220261212/F2",
        "sw01sde1009202605030320261212/A7",
        "sw01sde1009202605030420261212/5C",
        "sw01sde1009202605030520261212/11",
        "sw01sde1009202605030620261212/C6",
        "sw01sde1009202605030820261212/30",
        "sw01sde1009202605030920261212/E5",
        "sw01sde1009202605031020261212/DA",
        "sw01sde1009202605031120261212/8F",
        "sw01sde1009202605031220261212/44",
        "sw01sde0107202604030720261212/D7",
        "sw01sde0109202605030720261212/9C",
        "sw01dde0106202605031220261212/CB",
        "sw01dde0107202604030720261212/1B",
        "sw01dde0109202605031220261212/A9",
        "sw01sde0106202605030720261212/BE",
        "sw01sde0107202604030920261212/41",
        "sw01sde0109202605031220261212/65",
    ),
    "20261213": (
        "sw01dde0106202605040120261213/F4",
        "sw01dde0107202604041220261213/14",
        "sw01dde0109202605040720261213/10",
    ),
}
TOKEN = re.compile(r"(?:sw|pw)01(?:dd[de]|sd[de])(?:01|10)(\d{2})(\d{4})(\d{2})(\d{2})(\d{2})(\d{8})/([0-9a-fA-F]{2})")
HOSTS = ("https://sp.jra.jp", "https://app.jra.jp")
VENUES = {"01":"札幌","02":"函館","03":"福島","04":"新潟","05":"東京","06":"中山","07":"中京","08":"京都","09":"阪神","10":"小倉"}
_LINKS = {}
_PAGES = {}

def norm(s):
    return unicodedata.normalize("NFKC", str(s or ""))

def tokens(text):
    return [m.group(0) for m in TOKEN.finditer(unquote(unescape(text)))]

def token_key(token):
    m = TOKEN.fullmatch(token)
    track, year, meeting, day, race, iso, _ = m.groups()
    return (year+track+meeting+day+race, iso, token[4:7].startswith("s"))

def register(text):
    for token in tokens(text):
        key = token_key(token)
        if token not in _LINKS.setdefault(key, []):
            _LINKS[key].append(token)

def url_for(host, token):
    page = "S" if token_key(token)[2] else "D"
    return f"{host}/JRADB/access{page}.html?CNAME={token}"

def page_meta(html, rid, target):
    soup = BeautifulSoup(html, "lxml")
    date_key = f"{target.year}年{target.month}月{target.day}日"
    venue = VENUES[rid[4:6]]
    date_heading = next((norm(h.get_text(" ",strip=True)) for h in soup.find_all(["h2","h3","h4"])
                         if date_key in norm(h.get_text(" ",strip=True)) and venue in norm(h.get_text(" ",strip=True))), "")
    if not date_heading or not re.search(rf"{int(rid[6:8])}回\s*{venue}\s*{int(rid[8:10])}日", date_heading):
        raise ValueError("JRA meeting/date identity not confirmed")
    race_number = int(rid[-2:])
    name = ""
    for h in soup.find_all(["h2","h3","h4"]):
        v = norm(h.get_text(" ",strip=True))
        m = re.match(rf"^\s*{race_number}\s*(?:R|レース)\s*(.+)", v)
        if m:
            name = m.group(1).strip()
            break
    if not name:
        raise ValueError("JRA race number/name not confirmed")
    txt = norm(soup.get_text(" ", strip=True))
    m = re.search(r"コース\s*([\d,]+)m\s*(芝|ダート|ダ|障害)", txt)
    if m:
        distance, surface = int(m.group(1).replace(",","")), m.group(2)
    else:
        m = re.search(r"(芝|ダート|ダ|障害)\s*([\d,]+)m", txt)
        surface, distance = (m.group(1), int(m.group(2).replace(",",""))) if m else ("", None)
    if surface == "ダ":
        surface = "ダート"
    return soup, name, surface, distance


_PRIMED = set()
# Navigation tokens from public menu markup, including non-race selection links.
NAV_TOKEN = re.compile(r"(?:sw|pw)01([ds])[a-z]{2}[0-9a-zA-Z]{0,60}/[0-9a-fA-F]{2}")

def prime_official_links(target, request, *, result=False):
    iso=target.strftime("%Y%m%d")
    cache_key=(iso,result)
    if cache_key in _PRIMED:
        return
    _PRIMED.add(cache_key)
    register(" ".join(SEEDS.get(iso, ())))
    mode="s" if result else "d"
    page="S" if result else "D"
    for host in HOSTS:
        try:
            html=request(host+"/",referer=host+"/")
        except Exception:
            continue
        register(html)
        queue=list(dict.fromkeys(m.group(0) for m in NAV_TOKEN.finditer(unquote(unescape(html))) if m.group(1)==mode and not TOKEN.fullmatch(m.group(0))))
        visited=set()
        while queue and len(visited)<8:
            token=queue.pop(0)
            if token in visited:
                continue
            visited.add(token)
            try:
                html=request(f"{host}/JRADB/access{page}.html?CNAME={token}",referer=host+"/")
                register(html)
                # Follow menu/meeting choices, not individual unrelated races.
                for m in NAV_TOKEN.finditer(unquote(unescape(html))):
                    nav=m.group(0)
                    if m.group(1)==mode and not TOKEN.fullmatch(nav) and nav not in visited and (iso in nav or not re.search(r"20\d{6}",nav)):
                        queue.append(nav)
            except Exception:
                continue
        if any(k[1]==iso and k[2]==result for k in _LINKS):
            break


def fetch_official(rid, target, request, *, result=False):
    iso = target.strftime("%Y%m%d")
    key = (rid, iso, result)
    if key in _PAGES:
        return _PAGES[key]
    register(" ".join(SEEDS.get(iso, ())))
    # A venue's published race navigation carries the exact checksum links.
    if not _LINKS.get(key) and not any(k[1]==iso and k[2]==result for k in _LINKS):
        prime_official_links(target,request,result=result)
    seeds = [t for k,links in _LINKS.items() if k[1]==iso and k[2]==result and k[0][4:6]==rid[4:6] for t in links][:3]
    candidates = list(_LINKS.get(key, []))
    errors = []
    if not candidates:
        for seed in seeds:
            for host in HOSTS:
                try:
                    html = request(url_for(host, seed), referer=host+"/")
                    register(html)
                    if _LINKS.get(key):
                        break
                except Exception as exc:
                    errors.append(str(exc))
            if _LINKS.get(key):
                break
        candidates = list(_LINKS.get(key, []))
    for token in candidates:
        for host in HOSTS:
            url = url_for(host, token)
            try:
                html = request(url, referer=host+"/")
                page_meta(html, rid, target)
                register(html)
                _PAGES[key] = (html, url)
                return html, url
            except Exception as exc:
                errors.append(str(exc))
    raise ValueError("official JRA page unavailable: "+" | ".join(errors[-3:]))

def card_rows(soup, *, result=False):
    """Read the runner table, not odds, payout or race-navigation tables."""
    for table in soup.find_all("table"):
        headers = norm(" ".join(x.get_text(" ",strip=True) for x in table.find_all("th")))
        if not ("馬番" in headers and "馬名" in headers):
            continue
        if ("着順" in headers) != result:
            continue
        rows = {}
        last = None
        for row in table.find_all("tr"):
            cells = row.find_all(["td","th"], recursive=False)
            if not cells:
                continue
            texts = [norm(c.get_text(" ",strip=True)).strip() for c in cells]
            # The mobile card uses a row-spanned frame cell and, in the result
            # table, a leading finishing-position cell.
            for i in range(1, min(len(cells), 4)):
                if not re.fullmatch(r"\d{1,2}", texts[i-1]):
                    continue
                a = cells[i].find("a")
                if not a:
                    continue
                horse_name = norm(a.get_text(" ",strip=True)).strip()
                no = int(texts[i-1])
                if not 1 <= no <= 18 or not horse_name or not re.search(r"[ァ-ヶ一-龯]", horse_name):
                    continue
                # Results always have rank, frame and runner number before name
                # (some rows have a blank frame cell).
                if result and i < 2:
                    continue
                if no in rows:
                    raise ValueError("duplicate JRA runner")
                link = str(a.get("href",""))+" "+str(a.get("onclick",""))
                hm = re.search(r"(?<!\d)(20\d{8})(?!\d)",link)
                last = {"horse":no,"name":horse_name,"horseId":hm.group(1) if hm else "",
                        "text":row.get_text(" ",strip=True),"past":[]}
                rows[no] = last
                break
            else:
                if not result and last is not None:
                    text = row.get_text(" ",strip=True)
                    if "前走" in text or "前々走" in text or re.search(r"20\d{2}年\d{1,2}月\d{1,2}日",text):
                        last["past"].append(text)
        if rows and sorted(rows)==list(range(1,max(rows)+1)):
            return [rows[n] for n in sorted(rows)]
    raise ValueError("complete official JRA runner table not found")

def official_entries(html, rid, target):
    soup, _, _, _ = page_meta(html,rid,target)
    return [{"horse":r["horse"],"frame":None,"name":r["name"]} for r in card_rows(soup)]

def history_rows(raw, target):
    from predict_engine import parse_history_cell
    raw = norm(raw)
    ds = list(re.finditer(r"(20\d{2})年(\d{1,2})月(\d{1,2})日", raw))
    out = []
    for i,m in enumerate(ds):
        day = date(*(int(x) for x in m.groups()))
        if day >= target:
            continue
        tail = raw[m.end():ds[i+1].start() if i+1<len(ds) else len(raw)]
        # In the mobile layout rank/popularity appear before the date; in the
        # detailed layout they appear in the same cell after the date.
        prefix = raw[max(0,m.start()-75):m.start()]
        before = re.search(r"(?:前走|前々走|[34]走前)\s*(\d{1,2})着\s*(\d{1,2})番人気\s*$", prefix)
        after = re.search(r"(\d{1,2})着",tail)
        field = re.search(r"(\d{1,2})頭",tail)
        pop = re.search(r"(\d{1,2})番人気",tail)
        finish = int(before.group(1)) if before else (int(after.group(1)) if after else None)
        popularity = int(before.group(2)) if before else (int(pop.group(1)) if pop else None)
        if not finish or not field:
            continue
        # Strip the next run's preceding marker from the current run.
        tail = re.split(r"(?:前走|前々走|[34]走前)\s*\d{1,2}着",tail)[0]
        tail = re.sub(r"ダート\s*(\d+)",r"ダ\1",tail)
        h = parse_history_cell(f"{day:%Y.%m.%d} {tail}")
        if h:
            h["finish"],h["field"],h["popularity"] = finish,int(field.group(1)),popularity
            from prediction_logic_production import market_strength
            h["marketStrength"] = market_strength(popularity,h["field"])
            three = re.search(r"3F\s*(\d{2}\.\d)",tail)
            if three:
                h["last3f"] = float(three.group(1))
            weight = re.search(r"\(([4-6]\d(?:\.\d)?)\)",tail)
            if weight:
                h["carriedWeight"] = float(weight.group(1))
            out.append(h)
    return out[:4]

def official_rich_card(html,rid,target,base):
    from predict_engine import parse_age, parse_class_level
    soup, name, surface, distance = page_meta(html,rid,target)
    rows = card_rows(soup)
    if not surface or not distance:
        raise ValueError("official course not confirmed")
    expected = {int(e["horse"]):norm(e.get("name","")).replace(" ","") for e in base}
    actual = {r["horse"]:norm(r["name"]).replace(" ","") for r in rows}
    if set(actual)!=set(expected) or any(expected[n] and expected[n]!=actual[n] for n in expected):
        raise ValueError("official card roster does not match base entries")
    entries=[]
    for r in rows:
        raw = norm(r["text"])
        # Only historical run cells enter the index. Today's odds, popularity
        # and body weight remain excluded.
        past = history_rows(" ".join(r["past"]) or raw,target)
        weight = re.search(r"\(([4-6]\d(?:\.\d)?)\)",raw.split("前走")[0])
        entries.append({"no":r["horse"],"name":r["name"],"horseId":r["horseId"],
                        "age":parse_age(raw),"jockeyName":"","jockeyId":"",
                        "trainerName":"","trainerId":"","currentCarriedWeight":float(weight.group(1)) if weight else math.nan,
                        "histories":past})
    if "新馬" not in name and not any(e["histories"] for e in entries):
        raise ValueError("no verified prior runs in official card")
    return {"raceId":rid,"raceName":name,"classHint":"","classLevel":parse_class_level(name),
            "venue":VENUES[rid[4:6]],"raceNo":int(rid[-2:]),"surface":surface,"distanceM":distance,
            "entries":entries,"qualityWarnings":["JRA official four-run card fallback; unavailable fields left missing"]}

def keibalab_url(rid,target,result=False,host="www.keibalab.jp"):
    suffix = "raceresult.html" if result else ""
    return f"https://{host}/db/race/{target:%Y%m%d}{rid[4:6]}{rid[-2:]}/{suffix}"
