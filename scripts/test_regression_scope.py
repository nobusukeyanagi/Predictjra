"""Conservative regression scope: unknown or shared changes never skip checks."""
from run_regression_tests import changed_tests, selected_tests
assert changed_tests(["docs/ARCHITECTURE.md", "README.md"]) == []
assert {p.name for p in changed_tests(["styles.css", "logic-lab.html"])} == {"test_current_ui.py", "test_prediction_frontend.cjs"}
for changed in ("app.js", "scripts/core/policy.py", ".github/workflows/pages.yml", "data/races.json", "unknown.txt"):
    assert changed_tests([changed]) == selected_tests("full")
assert changed_tests(["styles.css", "scripts/core/policy.py"]) == selected_tests("full")
print("PASS conservative changed-file regression selection")
full = selected_tests("full")
assert all(p.is_file() for p in full)
assert all(not p.name.endswith("_real.py") for p in full)
assert "test_renewal_rule_compat.py" not in {p.name for p in full}
assert {"test_renewal_allocation.py", "test_renewal_single_lineage.py", "test_renewal_session.py"} <= {p.name for p in full}
print("PASS current self-contained regression scope and explicit historical replay separation")
