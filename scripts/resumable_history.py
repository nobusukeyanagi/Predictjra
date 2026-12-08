#!/usr/bin/env python3
"""Resumable, year-isolated historical backfill. Never modify live race data."""
from __future__ import annotations

import argparse
from datetime import date, datetime, timezone
from io import StringIO
import json
from pathlib import Path
import re
import shutil
import signal
import subprocess
import time
from urllib.parse import urljoin, urlparse

import pandas as pd
from bs4 import BeautifulSoup
import build_history_cache as facts

ROOT = Path(__file__).resolve().parents[1]
STORE = ROOT / "data/history_cache/backfill"
INDEX = ROOT / "data/history_years/index.json"
# JRA official annual race totals, not estimates or assumed twelve-race slots:
# https://jra.jp/company/about/outline/growth/kyoso/
TOTALS = {2022: 3456, 2023: 3456}
CALENDAR = "https://prc.jp/jraracingviewer/contents/seiseki/{year}/"
VERSION = "checkpoint-v1"


class BudgetExpired(BaseException):
    pass


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def read(path, default=None):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else default


def write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    temp.replace(path)


def year_dir(year):
    return STORE / str(year)


def plan_path(year):
    return year_dir(year) / "plan.json"


def day_path(year, day):
    return year_dir(year) / (day + ".json")


def published(year):
    return any(int(e["year"]) == year and int(e.get("raceCount", 0)) == TOTALS[year]
               for e in (read(INDEX, {}) or {}).get("years", []))


def calendar_dates(html, year):
    base = CALENDAR.format(year=year)
    dates = set()
    for a in BeautifulSoup(html, "lxml").find_all("a", href=True):
        url = urlparse(urljoin(base, a["href"]))
        m = re.fullmatch(r"/jraracingviewer/contents/seiseki/" + str(year) + r"/(\d{2})(\d{2})/(?:index\.html)?", url.path)
        if m and url.hostname in ("prc.jp", "www.prc.jp"):
            try:
                dates.add(date(year, int(m[1]), int(m[2])).isoformat())
            except ValueError:
                pass
    days = sorted(dates)
    if not 95 <= len(days) <= 130 or len({d[:7] for d in days}) != 12:
        raise ValueError(f"Incomplete official video calendar: {year}, {len(days)} dates")
    return days


def viewer_race_ids(html, target):
    soup = BeautifulSoup(html, "lxml")
    text = soup.get_text("\n", strip=True)
    if f"{target.year}年{target.month}月{target.day}日" not in re.sub(r"\s+", "", text):
        raise ValueError("Video calendar date not verified")
    ids = set()
    for heading in soup.find_all(["h2", "h3"]):
        m = re.fullmatch(r"(\d+)回(" + "|".join(facts.JRA_VENUE_CODES) + r")(\d+)日", re.sub(r"\s+", "", heading.get_text()))
        if not m:
            continue
        # A heading and its following content, until the next meeting heading.
        # Use the text slice after the exact heading to find listed race numbers.
        marker = heading.get_text(" ", strip=True)
        pos = text.find(marker, text.find(marker) + 1)
        if pos < 0:
            pos = text.find(marker)
        body = text[pos + len(marker):]
        end = re.search(r"\d+回(?:" + "|".join(facts.JRA_VENUE_CODES) + r")\d+日", body)
        if end:
            body = body[:end.start()]
        numbers = {int(x) for x in re.findall(r"(?m)^\s*(\d{1,2})\s*R(?=\s|$)", body) if 1 <= int(x) <= 12}
        prefix = f"{target.year}{facts.JRA_VENUE_CODES[m[2]]}{int(m[1]):02d}{int(m[3]):02d}"
        ids.update(f"{prefix}{n:02d}" for n in numbers)
    if not ids:
        raise ValueError("Video calendar contains no recognized race rows")
    return sorted(ids)


def valid_ids(ids, year):
    return bool(ids) and len(ids) == len(set(ids)) and all(
        facts.is_central_jra_race_id(rid) and rid.startswith(str(year)) and 1 <= int(rid[-2:]) <= 12
        for rid in ids)


def enumerate_day(day, observed):
    target = date.fromisoformat(day)
    errors = []
    # 2022/2023 each had 288 meeting-days and 3456 conducted races. Every
    # authoritative meeting list must therefore contain all twelve actual rows.
    # This is a validation gate, not a generator of assumed race IDs.
    def accept(ids):
        prefixes = {rid[:10] for rid in ids}
        return (valid_ids(ids, target.year) and set(observed).issubset(ids)
                and 1 <= len(prefixes) <= 3 and len(ids) == 12 * len(prefixes))
    for name, fetch in (
        ("JRA official", lambda: facts.discover_jra_calendar_race_ids(target)[0]),
        ("JRA Racing Viewer", lambda: viewer_race_ids(facts._request_web(CALENDAR.format(year=target.year) + target.strftime("%m%d") + "/index.html", attempts=2), target)),
        ("netkeiba completed list", lambda: facts.discover_db_race_ids(target)),
    ):
        try:
            ids = fetch()
            if accept(ids):
                return sorted(ids), name
            errors.append(f"{name}: incomplete or inconsistent IDs ({len(ids)})")
        except Exception as exc:
            errors.append(f"{name}: {exc}")
    raise ValueError(" | ".join(errors))


def observed_dates(source, year):
    observed = {}
    for path in sorted((source / "data/race_results" / str(year)).glob("*.csv")):
        if not facts.is_central_jra_race_id(path.stem):
            continue
        try:
            day = facts.result_date(facts.read_csv(path), path.stem)
            if day.startswith(str(year) + "-"):
                observed.setdefault(day, set()).add(path.stem)
        except Exception as exc:
            print(f"ARCHIVE_READ_WARNING {path.stem} {exc}", flush=True)
    return observed


def validated_pair(result, payout, rid, day):
    if facts.result_date(result, rid) != day:
        raise ValueError("Result date mismatch")
    card = facts.synthesize_card_from_result(result, rid)
    facts.validate_result_payout(result, payout, rid)
    # Exact combinations for all dead heats, not merely one compatible trifecta.
    import itertools
    groups = facts._top3_groups(result)
    positions = {horse: pos for pos, horses in groups.items() for horse in horses}
    required = {combo for combo in itertools.permutations(positions, 3)
                if [positions[n] for n in combo] == sorted(positions[n] for n in combo)
                and sorted(positions[n] for n in combo) == sorted(positions.values())[:3]}
    tri = payout[payout["bet_type"].astype(str).isin(["三連単", "3連単"])]
    combos = [tuple(int(n) for n in re.findall(r"\d+", str(v))) for v in tri["combination"]]
    if set(combos) != required or len(combos) != len(set(combos)):
        raise ValueError("Incomplete or duplicate trifecta payout combinations")
    return card


def obtain(source, rid, day):
    result_path = source / "data/race_results" / rid[:4] / (rid + ".csv")
    payout_path = source / "data/race_payouts" / (rid + ".csv")
    result = None
    if result_path.is_file():
        try:
            candidate = facts.read_csv(result_path)
            if facts.result_date(candidate, rid) == day:
                facts.synthesize_card_from_result(candidate, rid)
                result = candidate
        except Exception:
            pass
    if result is not None and payout_path.is_file():
        try:
            payout = facts.read_csv(payout_path)
            validated_pair(result, payout, rid, day)
            return result, payout, "archive"
        except Exception:
            pass
    if result is not None:
        try:
            payout, url = facts.fetch_multisource_payout(rid)
            validated_pair(result, payout, rid, day)
            return result, payout, url
        except Exception:
            pass
    # Independently parse and validate each source. A successful HTTP response or
    # even a successfully parsed but inconsistent result cannot finish a race.
    target = date.fromisoformat(day)
    errors = []
    for fetch in (facts.fetch_sportsnavi_result, facts.fetch_netkeiba_result_with_fallback):
        try:
            result, payout, url = fetch(rid, target)
            validated_pair(result, payout, rid, day)
            return result, payout, url
        except Exception as exc:
            errors.append(str(exc))
    raise RuntimeError(" | ".join(errors))


def decode(pair, rid, day):
    result = pd.read_csv(StringIO(pair["result"]))
    payout = pd.read_csv(StringIO(pair["payout"]))
    return result, payout, validated_pair(result, payout, rid, day)


def state(year):
    plan = read(plan_path(year), {}) or {}
    days = plan.get("dates", [])
    records = [read(day_path(year, d), {}) or {} for d in days]
    expected = [rid for rec in records for rid in rec.get("expected", [])]
    completed = [rid for rec in records for rid in rec.get("pairs", {}) if rid in rec.get("expected", [])]
    finished = sum(bool(rec.get("expected")) and set(rec["expected"]) == set(rec.get("pairs", {})) for rec in records)
    errors = sum(len(rec.get("errors", {})) for rec in records)
    complete = (bool(days) and finished == len(days)
                and len(expected) == len(set(expected)) == len(completed) == len(set(completed)) == TOTALS[year])
    return {"year": year, "calendarDays": len(days), "enumeratedDays": sum(bool(r.get("expected")) for r in records),
            "finishedDays": finished, "expectedRaceCount": TOTALS[year], "enumeratedRaces": len(expected),
            "validatedRaces": len(completed), "unresolvedErrors": errors, "complete": complete}


def checkpoint(year):
    progress = state(year)
    progress["updatedAt"] = now()
    write(year_dir(year) / "progress.json", progress)
    rel = str(year_dir(year).relative_to(ROOT))
    subprocess.run(["git", "add", "--", rel], cwd=ROOT, check=True)
    if subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=ROOT).returncode == 0:
        return
    subprocess.run(["git", "commit", "-m", f"Checkpoint {year}: {progress['validatedRaces']}/{TOTALS[year]} races"], cwd=ROOT, check=True)
    for attempt in range(10):
        if subprocess.run(["git", "push", "origin", "HEAD:main"], cwd=ROOT).returncode == 0:
            print("PROGRESS " + json.dumps(progress), flush=True)
            return
        subprocess.run(["git", "fetch", "origin", "main"], cwd=ROOT, check=True)
        if subprocess.run(["git", "rebase", "origin/main"], cwd=ROOT).returncode:
            subprocess.run(["git", "rebase", "--abort"], cwd=ROOT)
            raise RuntimeError("Checkpoint conflicts with newer main; refusing force push")
        time.sleep(min(30, 3 * (attempt + 1)))
    raise RuntimeError("Checkpoint could not be pushed")


def acquire(year, source, minutes):
    if state(year)["complete"]:
        print("Already acquired", year)
        return
    # Shorter bounded retry cycle; never bypass a source's rate limits.
    original = facts._request_web
    def bounded(url, **kwargs):
        kwargs["attempts"] = min(2, kwargs.get("attempts", 2))
        return original(url, **kwargs)
    facts._request_web = bounded
    observed = observed_dates(source, year)
    plan = read(plan_path(year), {}) or {}
    # A cooperative deadline is checked between races and dates. Never interrupt
    # a git transaction or rebase using SIGALRM, which can strand a checkpoint.
    deadline = time.monotonic() + minutes * 60
    def check_budget():
        if time.monotonic() >= deadline:
            raise BudgetExpired()
    dirty = False
    try:
        if not plan.get("dates"):
            dates = calendar_dates(facts._request_web(CALENDAR.format(year=year), attempts=2), year)
            # Archive observations may not be silently omitted by a partial calendar.
            dates = sorted(set(dates) | set(observed))
            plan = {"year": year, "version": VERSION, "dates": dates, "calendar": CALENDAR.format(year=year)}
            write(plan_path(year), plan)
            checkpoint(year)
        queue = []
        for day in plan["dates"]:
            rec = read(day_path(year, day), {}) or {}
            if rec.get("expected") and set(rec["expected"]) == set(rec.get("pairs", {})):
                continue
            queue.append((rec.get("lastAttempt", ""), day))
        if not queue and not state(year)["complete"]:
            # A calendar/count mismatch is not successful completion. Re-enumerate
            # one bounded slice from the oldest independent audit and keep all
            # validated pair data, including superseded pairs for investigation.
            fresh_dates = calendar_dates(facts._request_web(CALENDAR.format(year=year), attempts=2), year)
            fresh_dates = sorted(set(fresh_dates) | set(observed))
            if fresh_dates != plan["dates"]:
                plan["dates"] = fresh_dates
                write(plan_path(year), plan)
                checkpoint(year)
            audit_queue = sorted(plan["dates"], key=lambda d: ((read(day_path(year, d), {}) or {}).get("lastEnumerationAudit", ""), d))
            for day in audit_queue:
                check_budget()
                path = day_path(year, day)
                rec = read(path, {}) or {"date": day, "pairs": {}, "errors": {}}
                rec["lastEnumerationAudit"] = now()
                try:
                    ids, src = enumerate_day(day, observed.get(day, set()))
                    rec["expected"] = ids
                    rec["enumerationSource"] = src
                    rec.setdefault("excludedPairs", {})
                    for rid in list(rec.get("pairs", {})):
                        if rid not in ids:
                            rec["excludedPairs"][rid] = rec["pairs"].pop(rid)
                    for rid in ids:
                        if rid in rec["excludedPairs"] and rid not in rec["pairs"]:
                            rec["pairs"][rid] = rec["excludedPairs"].pop(rid)
                    rec.setdefault("errors", {}).pop("enumerationAudit", None)
                except Exception as exc:
                    rec.setdefault("errors", {})["enumerationAudit"] = str(exc)[:1500]
                write(path, rec)
                checkpoint(year)
                if state(year)["complete"]:
                    break
            print("ANNUAL COUNT REAUDIT", json.dumps(state(year)), flush=True)
            return
        for _, day in sorted(queue):
            check_budget()
            path = day_path(year, day)
            rec = read(path, {}) or {"date": day, "pairs": {}, "errors": {}}
            rec["lastAttempt"] = now()
            rec.setdefault("pairs", {})
            rec.setdefault("errors", {})
            if not rec.get("expected"):
                try:
                    ids, src = enumerate_day(day, observed.get(day, set()))
                    rec["expected"] = ids
                    rec["enumerationSource"] = src
                    rec["errors"].pop("enumeration", None)
                except Exception as exc:
                    rec["errors"]["enumeration"] = str(exc)[:1500]
                    write(path, rec)
                    dirty = True
                    checkpoint(year)
                    dirty = False
                    continue
            write(path, rec)
            dirty = True
            since = 0
            for rid in rec["expected"]:
                if rid in rec["pairs"]:
                    continue
                check_budget()
                try:
                    result, payout, src = obtain(source, rid, day)
                    rec["pairs"][rid] = {"result": result.to_csv(index=False),
                                         "payout": payout.to_csv(index=False), "source": src}
                    rec["errors"].pop(rid, None)
                    print(f"OK {day} {rid} {src}", flush=True)
                except Exception as exc:
                    rec["errors"][rid] = str(exc)[:1500]
                    print(f"RETRY {day} {rid}: {exc}", flush=True)
                write(path, rec)
                dirty = True
                # Archived local pairs are cheap; checkpoint each day. For web
                # retrieval, limit the amount of unsaved work to five attempts.
                if rec["pairs"].get(rid, {}).get("source") != "archive":
                    since += 1
                if since >= 5:
                    checkpoint(year)
                    dirty = False
                    since = 0
            if dirty:
                checkpoint(year)
                dirty = False
    except BudgetExpired:
        print("Time budget reached; saving checkpoint for next scheduled run", flush=True)
    finally:
        facts._request_web = original
        if dirty:
            checkpoint(year)
    print("FINAL " + json.dumps(state(year)), flush=True)


def prepare(year, upstream, output, manifest_path):
    if not state(year)["complete"]:
        raise RuntimeError(f"{year} not fully acquired")
    # Preserve earlier actual history when available, but never use future seasons.
    base = output / "data"
    for folder in (upstream / "data/race_results").glob("*"):
        if folder.is_dir() and folder.name.isdigit() and int(folder.name) < year:
            shutil.copytree(folder, base / "race_results" / folder.name, dirs_exist_ok=True)
    counts = {}
    prior_years = [y for y in TOTALS if y < year and state(y)["complete"]]
    for y in [*sorted(prior_years), year]:
        plan = read(plan_path(y))
        for day in plan["dates"]:
            rec = read(day_path(y, day))
            for rid in rec["expected"]:
                result, payout, card = decode(rec["pairs"][rid], rid, day)
                paths = [(base / "race_results" / str(y) / (rid + ".csv"), result)]
                if y == year:
                    compact = day.replace("-", "")
                    paths.extend([
                        (base / "race_payouts" / (rid + ".csv"), payout),
                        (base / "race_cards" / compact / (rid + ".csv"), card),
                        (base / "predictions" / compact / (rid + ".csv"), facts.synthesize_runner_snapshot(card, rid)),
                    ])
                for path, frame in paths:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    frame.to_csv(path, index=False, encoding="utf-8-sig")
            if y == year:
                counts[day] = len(rec["expected"])
    if sum(counts.values()) != TOTALS[year]:
        raise ValueError("Annual coverage mismatch")
    write(manifest_path, {"cacheVersion": VERSION, "generatedAt": now(), "sourceCommit": facts.source_commit(upstream),
                          "safeDates": sorted(counts), "availableDates": sorted(counts), "dateRaceCounts": counts,
                          "skippedDates": [], "verifiedAnnualRaceCount": TOTALS[year],
                          "priorCheckpointYears": prior_years})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["acquire", "prepare", "status", "needed", "ready"])
    parser.add_argument("--year", type=int, choices=sorted(TOTALS), required=True)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--minutes", type=int, default=20)
    args = parser.parse_args()
    y = args.year
    if args.command == "status":
        print(json.dumps(state(y)))
    elif args.command == "needed":
        print("true" if not state(y)["complete"] else "false")
    elif args.command == "ready":
        entry = next((e for e in (read(INDEX, {}) or {}).get("years", []) if int(e["year"]) == y), {})
        needs_prior = y == 2023 and state(2022)["complete"] and 2022 not in entry.get("priorCheckpointYears", [])
        print("true" if state(y)["complete"] and (not published(y) or needs_prior) else "false")
    elif args.command == "prepare":
        prepare(y, args.source, args.output, args.manifest)
    else:
        acquire(y, args.source, args.minutes)


if __name__ == "__main__":
    main()
