"""Check stage ordering and failure isolation without reading research data."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import dashboard_pipeline as pipeline


def test_pipeline():
    stages = []

    def stage(name):
        def run(data):
            stages.append(name)
            data[name] = True
        return run

    def normalize(data):
        stages.append("normalize")
        assert data["theoryNumber"] == "R290-01"
        data["theoryNumber"] = "R290-01"

    def verify(data):
        stages.append("verify")
        assert data["theoryNumber"] == "R290-01"

    def audit(path):
        stages.append("audit")
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["theoryNumber"] == "R290-01"
        assert all(data[k] for k in ("clock", "rules", "pools", "best"))
        assert "lineage" not in data

    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "logic-lab.json"
        with (
            patch.object(pipeline.display_clock, "apply", stage("clock")),
            patch.object(pipeline.parent_rule_display, "enrich", stage("rules")),
            patch.object(pipeline.parent_rule_display, "annotate_pools", stage("pools")),
            patch.object(pipeline.historical_best, "apply", stage("best")),
            patch.object(pipeline.public_identifiers, "normalize", normalize),
            patch.object(pipeline.public_identifiers, "verify_dashboard", verify),
            patch.object(pipeline.candidate_lineage, "enrich", stage("lineage")),
        ):
            path.write_text('{"theoryNumber":"R290-01"}', encoding="utf-8")
            pipeline.finalize_dashboard(path, audit)
            assert stages == ["clock", "rules", "pools", "best", "audit", "normalize", "verify", "lineage"]
            result = json.loads(path.read_text(encoding="utf-8"))
            assert result["theoryNumber"] == "R290-01" and result["lineage"]

            def reject(path):
                raise ValueError("rejected original-number audit")

            stages.clear()
            path.write_text('{"theoryNumber":"R290-01"}', encoding="utf-8")
            try:
                pipeline.finalize_dashboard(path, reject)
            except ValueError:
                pass
            else:
                raise AssertionError("audit failure must stop publication")
            assert stages == ["clock", "rules", "pools", "best"]
            assert json.loads(path.read_text(encoding="utf-8"))["theoryNumber"] == "R290-01"


if __name__ == "__main__":
    test_pipeline()
    print("PASS dashboard pipeline order and failed-audit isolation")
