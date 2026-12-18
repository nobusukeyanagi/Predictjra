#!/usr/bin/env bash
# Shared cheap structural checks before the expensive data build.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
if git grep -n -I -E 'nobusukeyanagi/[P]redictjra|nobusukeyanagi\.github\.io/[P]redictjra' -- . ':!data/**' ':!.github/workflows/pages.yml'; then
  echo "::error::Legacy mixed-case repository URL in tracked source"
  exit 1
fi
node --check logic-lab.js
node --check scripts/test_browser.cjs
python3 scripts/test_renewal_ui.py
PYTHONPATH=scripts python3 -S .github/pages/test_theory_matrix.py
PYTHONPATH=scripts python3 -S .github/pages/test_dashboard_pipeline.py
PYTHONPATH=scripts python3 -S .github/pages/test_cultivation_changes.py
PYTHONPATH=scripts python3 -S .github/pages/test_historical_best.py
PYTHONPATH=scripts python3 -S .github/pages/test_parent_rule_boundary.py
PYTHONPATH=scripts python3 -S .github/pages/test_candidate_matrix_boundary.py
