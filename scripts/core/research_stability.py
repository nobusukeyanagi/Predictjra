"""Descriptive paired month-block resampling, never an adoption criterion."""
import random


def paired_month_variation(reports, candidate_id, years, draws=1000):
    """Resample complete paired calendar months; stake-weighted ROI gap.

    This is a retrospective sensitivity range, not an independent holdout
    confidence interval. Partial final months are kept as observed blocks.
    """
    pairs = []
    for year in years:
        for month, rows in sorted(reports[year].get("monthly", {}).items()):
            candidate, baseline = rows.get(candidate_id), rows.get("baseline")
            if candidate is None or baseline is None:
                return {"available": False, "reason": "missing-monthly-evidence"}
            if candidate["n"] != baseline["n"]:
                return {"available": False, "reason": "unmatched-races"}
            pairs.append((candidate, baseline))
    if len(pairs) < 6:
        return {"available": False, "reason": "fewer-than-six-months", "months": len(pairs)}
    # Monthly coverage must match the reported annual evidence.
    for year in years:
        totals = reports[year]["totals"]
        months = reports[year].get("monthly", {}).values()
        for key in (candidate_id, "baseline"):
            if any(sum(row[key][field] for row in months) != totals[key][field]
                   for field in ("n", "win", "tri", "winStake", "triStake")):
                return {"available": False, "reason": "monthly-annual-mismatch"}
    def gap(sample):
        values = []
        for side in (0, 1):
            sums = {k: sum(pair[side][k] for pair in sample)
                    for k in ("win", "tri", "winStake", "triStake")}
            if not sums["winStake"] or not sums["triStake"]:
                return None
            values.append(50*(sums["win"]/sums["winStake"] + sums["tri"]/sums["triStake"]))
        return values[0]-values[1]
    rng = random.Random(165031)
    samples = sorted(value for _ in range(draws)
                     if (value := gap(rng.choices(pairs, k=len(pairs)))) is not None)
    if len(samples) != draws:
        return {"available": False, "reason": "zero-stake-resample"}
    return {"available": True, "months": len(pairs), "draws": draws,
            "observedGap": gap(pairs), "gapP025": samples[int((draws-1)*.025)],
            "gapP975": samples[int((draws-1)*.975)],
            "positiveFraction": sum(v>0 for v in samples)/draws,
            "method": "paired-calendar-month-resampling-v1", "notIndependentHoldout": True}
