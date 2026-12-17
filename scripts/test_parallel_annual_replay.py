"""Real frozen annual replay equivalence before activation."""
import os
from pathlib import Path
from unittest.mock import patch
import continuous_lab as lab
from core.renewal_envelope import read_envelope
from core.renewal_inference import replay,parallel_replay
from core.renewal_generation import structure
ROOT=Path(__file__).resolve().parents[1]
def main():
    # R300 is an immutable completed round with a selection-family champion.
    base=ROOT/"data/history_cache/continuous_lab"
    plan=read_envelope(base/"renewal_sessions/300/plan.json.gz")
    report=lab.load(base/"rounds/300/report.json")
    winner=report["champion"]
    model=plan["tasks"][winner["modelId"]]["model"]
    rule=winner["spec"]["rule"]
    assert structure(model)["family"]!="expanded"
    days=[d for y in (2020,2021) for d in lab.read_year(plan["sourceCommit"],y)]
    expected=replay(model,rule,days)
    # Actual process-pool execution; only the CPU-count gate is overridden.
    with patch("os.cpu_count",return_value=max(4,os.cpu_count() or 1)):
        actual=parallel_replay(model,rule,days)
    assert actual==expected and actual
    from core.prediction_fingerprint import PredictionFingerprint
    for y in (2020,2021):
        fp=PredictionFingerprint()
        for d in days:
            if int(d["date"][:4])!=y:continue
            for r in d["races"]:
                if not lab.excluded(r):fp.add(d["date"],r["raceId"],actual[r["raceId"]])
        assert fp.value()==winner["predictionFingerprints"][str(y)]
    print("PASS parallel annual replay equals serial and frozen R300 predictions",len(actual),flush=True)
if __name__=="__main__":main()
