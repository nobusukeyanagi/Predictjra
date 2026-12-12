"""Independent historical meeting and horse-history discovery with exact IDs."""
import re
from datetime import date
from bs4 import BeautifulSoup
from core.json_io import write_json
import research_period as period

BASE=period.ROOT/period.REL
SPORT="https://sports.yahoo.co.jp/keiba"
def monthly_meetings(html,year,month):
    soup=BeautifulSoup(html,"lxml")
    out={}
    for a in soup.find_all("a",href=True):
        m=re.search(r"/keiba/race/list/(\d{8})(?:[/?#]|$)",a["href"])
        row=a.find_parent("tr")
        if not m or not row:continue
        prefix=str(year)[:2]+m.group(1)
        if prefix[:4]!=str(year) or prefix[4:6] not in {f"{i:02d}" for i in range(1,11)}:continue
        label=re.sub(r"\s+","",row.get_text(" ",strip=True))
        d=re.search(r"(?<!\d)(\d{1,2})日[（(]",label)
        if not d:continue
        day=date(year,month,int(d.group(1))).isoformat()
        if prefix in out and out[prefix]!=day:raise ValueError("meeting date conflict")
        out[prefix]=day
    if not out:raise ValueError("no monthly meetings")
    return out

def meeting_calendar(year,folder,deadline):
    import time
    import build_history_cache as facts
    import race_grade_backfill as grades
    monthly=period.load(folder/"meetings.json",{})
    exact=period.load(folder/"meeting_races.json",{})
    classes=period.load(folder/"classes.json",{})
    for month in range(1,13):
        if str(month) in monthly:continue
        if time.monotonic()>=deadline:return None
        url=f"{SPORT}/schedule/monthly?month={month}&year={year}"
        html=facts._request_web(url,pause=.04,attempts=2)
        monthly[str(month)]=monthly_meetings(html,year,month)
        write_json(folder/"meetings.json",monthly)
    meetings={p:d for m in monthly.values() for p,d in m.items()}
    for prefix,day in sorted(meetings.items(),key=lambda kv:(kv[1],kv[0])):
        if prefix in exact:continue
        if time.monotonic()>=deadline:return None
        url=f"{SPORT}/race/list/{prefix[2:]}"
        try:
            html=facts._request_web(url,pause=.04,attempts=2)
            text=BeautifulSoup(html,"lxml").get_text(" ",strip=True)
            d=date.fromisoformat(day)
            if not re.search(rf"{d.year}年\s*0?{d.month}月\s*0?{d.day}日",text):raise ValueError("meeting date not confirmed")
            ids=facts.extract_sportsnavi_meeting_race_ids(html,prefix)
            if not ids:raise ValueError("empty meeting")
            exact[prefix]=ids
            classes.update(grades.parse(html,prefix[2:],day))
            write_json(folder/"classes.json",classes)
            write_json(folder/"meeting_races.json",exact)
        except Exception as exc:
            print("MEETING RETRY",prefix,exc,flush=True)
    if len(exact)!=len(meetings):return None
    from research_extension import all_dates,validate_calendar
    calendar={d.isoformat():[] for d in all_dates(year)}
    for prefix,day in meetings.items():calendar[day].extend(exact[prefix])
    calendar={d:sorted(rs) for d,rs in calendar.items()}
    validate_calendar(calendar,year)
    return calendar

def horse_prior_links(html,horse_id):
    soup=BeautifulSoup(html,"lxml")
    # A genuine horse page includes the complete 出走レース table; reject error pages.
    for table in soup.find_all("table"):
        headers=re.sub(r"\s+","",table.get_text(" ",strip=True))
        if not all(k in headers for k in ("日付","レース","着順","馬番","通過順位")):continue
        out={}
        for row in table.find_all("tr"):
            cells=row.find_all(["td","th"],recursive=False)
            if not cells:continue
            m=re.search(r"(20\d{2})/(\d{1,2})/(\d{1,2})",cells[0].get_text(" ",strip=True))
            if not m:continue
            day=date(*map(int,m.groups()))
            if day.year>=2020:continue
            for a in row.find_all("a",href=True):
                rid=re.search(r"/keiba/race/(?:index|result|denma)/(\d{10})(?:[/?#]|$)",a["href"])
                if not rid:continue
                full="20"+rid.group(1)
                if full[:4]!=str(day.year) or full[4:6] not in {f"{i:02d}" for i in range(1,11)}:continue
                out[full]=day.isoformat()
        return out
    raise ValueError("horse history table not found")
