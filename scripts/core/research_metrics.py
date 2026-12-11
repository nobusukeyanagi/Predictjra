"""Pure research scoring functions, independent of public dashboard I/O."""
import math


def ratio(n, d):
    return 100 * n / d if d else None


def totals(t):
    if not t:
        return None
    return {
        "races": t.get("n", 0),
        "winROI": ratio(t.get("win", 0), t.get("winStake", 0)),
        "triROI": ratio(t.get("tri", 0), t.get("triStake", 0)),
        "winCappedROI": ratio(t.get("winCapped", 0), t.get("winStake", 0)),
        "triCappedROI": ratio(t.get("triCapped", 0), t.get("triStake", 0)),
        "winStake": t.get("winStake", 0),
        "triStake": t.get("triStake", 0),
        "winHits": t.get("winHits", 0),
        "triHits": t.get("triHits", 0),
    }


def mean_roi(row):
    """Absolute percentage, not a difference from R0."""
    if not row:
        return None
    win, tri = row.get("winROI"), row.get("triROI")
    if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in (win, tri)):
        return None
    return (win + tri) / 2


def research_score(candidate):
    return mean_roi(totals(candidate.get("development")))


def ranked_for_research(report):
    def key(candidate):
        value = research_score(candidate)
        return (-value if value is not None else math.inf, candidate["id"])

    return sorted(report.get("ranked") or [], key=key)


def best_for_research(report):
    records = ranked_for_research(report)
    previous = report.get("champion")
    if previous and research_score(previous) is not None:
        if not records or research_score(records[0]) is None or research_score(previous) > research_score(records[0]):
            return previous
    return records[0] if records else previous


def total_score(candidate, base=None):
    years = candidate.get("yearly", {})
    if not years or (base is not None and set(years) != set(base)) or any(not v for v in years.values()):
        return None
    values = []
    for kind in ("win", "tri"):
        stake = sum(v[kind + "Stake"] for v in years.values())
        if not stake or any(v.get(kind + "ROI") is None for v in years.values()):
            return None
        values.append(sum(v[kind + "Stake"] * v[kind + "ROI"] for v in years.values()) / stake)
    return sum(values) / 2
