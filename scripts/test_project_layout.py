#!/usr/bin/env python3
"""Regression checks for the repository's maintenance/import boundaries."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise AssertionError(f"could not load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def test_root_d2_is_compatibility_shim():
    root_text = (ROOT / "single_win_d2.py").read_text(encoding="utf-8")
    assert "from scripts.single_win_d2 import *" in root_text
    assert "HistGradientBoostingClassifier" not in root_text

    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from scripts import single_win_d2 as canonical
    compat = load_module("compat_d2", ROOT / "single_win_d2.py")
    assert compat.MODEL_VERSION == canonical.MODEL_VERSION
    assert compat.Policy is canonical.Policy


def test_root_d2_cli_and_test_are_shims():
    optimizer = (ROOT / "optimize_single_win_d2.py").read_text(encoding="utf-8")
    root_test = (ROOT / "test_single_win_d2.py").read_text(encoding="utf-8")
    assert "from scripts.optimize_single_win_d2 import main" in optimizer
    assert "from scripts.test_single_win_d2 import" in root_test
    assert optimizer.count("def ") == 0
    assert root_test.count("def ") == 0


def test_prediction_import_boundaries():
    compat = (ROOT / "scripts" / "prediction_logic.py").read_text(encoding="utf-8")
    live = (ROOT / "scripts" / "predict_engine.py").read_text(encoding="utf-8")
    rebuild = (ROOT / "scripts" / "rebuild_history.py").read_text(encoding="utf-8")
    assert "from prediction_logic_production import *" in compat
    assert "from prediction_logic_production import" in live
    assert "from prediction_logic_candidate import" in rebuild


def test_shared_baseline_and_policy():
    import hashlib
    from core.policy import BASE_RESEARCH_YEARS, VALIDATION_START, METRICS
    from jra import baseline_v68
    import prediction_logic_candidate as candidate
    import prediction_logic_production as production
    frozen = ROOT / "scripts/jra/baseline_v68.py"
    raw = frozen.read_bytes()
    assert hashlib.sha1(f"blob {len(raw)}".encode() + bytes([0]) + raw).hexdigest() == "f0561dbc5e4a1ca63a6744479fa22213c2e7df6d"
    if candidate.MODEL_VERSION == baseline_v68.MODEL_VERSION:
        assert candidate.select_prediction is baseline_v68.select_prediction
    assert production.select_prediction is baseline_v68.select_prediction
    assert BASE_RESEARCH_YEARS == (2022, 2023, 2024) and VALIDATION_START == 2025
    assert METRICS[:2] == ("winROI", "triROI")


def test_header_has_only_research_link():
    html = (ROOT / "index.html").read_text(encoding="utf-8")
    js = (ROOT / "app.js").read_text(encoding="utf-8")
    css = (ROOT / "styles.css").read_text(encoding="utf-8")
    assert "logic-info-button" not in html + js
    assert "logic-modal" not in js + css
    assert "logic-lab.html" in html
    assert 'src="./assets/prediction-core.js"' in html
    assert (ROOT / "assets/prediction-core.js").is_file()
    assert "function openIndexDetail" not in js
    assert "race-detail-trigger" not in js + css
    assert "index-modal" not in js + css


def main():
    tests = [
        test_root_d2_is_compatibility_shim,
        test_root_d2_cli_and_test_are_shims,
        test_prediction_import_boundaries,
        test_shared_baseline_and_policy,
        test_header_has_only_research_link,
    ]
    for test in tests:
        test()
        print(f"PASS {test.__name__}")
    print(f"OK: {len(tests)} project-layout regression tests passed")


if __name__ == "__main__":
    main()


def test_shared_json_and_metrics():
    import json
    from tempfile import TemporaryDirectory
    from core.json_io import read_json, write_json
    from core.research_metrics import total_score
    from build_lab_dashboard import total_score as dashboard_score
    assert dashboard_score is total_score
    with TemporaryDirectory() as tmp:
        path=Path(tmp)/"nested"/"data.json"
        assert read_json(path,{})=={}
        try:read_json(path)
        except FileNotFoundError:pass
        else:raise AssertionError("Missing required JSON accepted")
        value={"z":"日本語","a":[1,2]}
        for options in ({},{"sort_keys":True},{"indent":2}):
            write_json(path,value,**options)
            expected={"ensure_ascii":False,"allow_nan":False,**options}
            if "indent" not in options:expected["separators"]=(",",":")
            assert path.read_bytes()==(json.dumps(value,**expected)+"\n").encode()
            assert read_json(path)==value
        original=path.read_bytes()
        for obj,options in (({"nan":float("nan")},{}),(value,{"max_bytes":1})):
            try:write_json(path,obj,**options)
            except ValueError:pass
            else:raise AssertionError("Invalid JSON accepted")
            assert path.read_bytes()==original
        path.write_text("{",encoding="utf-8")
        try:read_json(path,{})
        except ValueError:pass
        else:raise AssertionError("Corrupt JSON treated as missing")
        assert not list(path.parent.glob("*.tmp"))
    print("PASS shared JSON byte compatibility and failure isolation")

if __name__=="__main__":
    test_shared_json_and_metrics()
