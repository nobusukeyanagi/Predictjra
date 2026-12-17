#!/usr/bin/env bash
# Shared public artifact build; run at repository root, never write research state.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

rm -rf _site
mkdir -p _site

# Explicit public allowlist. Keep historical raw race files solely
# for the existing browser fallback; do not copy repository internals.
cp index.html app.js styles.css logic-lab.html logic-lab.js logic-lab.css _site/
for asset in favicon.ico favicon.png favicon.svg apple-touch-icon.png CNAME; do
  if [[ -f "$asset" ]]; then cp "$asset" _site/; fi
done
mkdir -p _site/assets _site/data/history_years
cp assets/prediction-core.js _site/assets/
cp data/races.json _site/data/
cp data/history_years/index.json _site/data/history_years/
for file in data/history_years/????-??.json; do
  [[ -f "$file" ]] && cp "$file" _site/data/history_years/
done
if [[ -d images ]]; then cp -a images _site/; fi

# Expose only compact aggregate research data, not raw caches or future picks.
python3 scripts/production_replay.py --publish _site
python3 -S .github/pages/public_identifiers.py races _site
node scripts/normalize_debut_races.cjs _site .
python3 scripts/build_prediction_lists.py _site
python3 scripts/test_current_ui.py
node scripts/test_prediction_frontend.cjs
node scripts/build_race_catalogue.cjs _site
python3 scripts/test_race_integrity.py
python3 scripts/audit_race_integrity.py _site
python3 scripts/test_public_rounds.py
python3 -S scripts/build_lab_dashboard.py --output _site/data/logic-lab.json
python3 -S .github/pages/display_clock.py _site/data/logic-lab.json
PYTHONPATH=scripts python3 -S .github/pages/parent_rule_display.py _site/data/logic-lab.json
python3 scripts/test_public_rounds.py _site/data/logic-lab.json
python3 -S .github/pages/public_identifiers.py dashboard _site
PYTHONPATH=scripts python3 -S .github/pages/candidate_lineage.py _site/data/logic-lab.json
python3 -S .github/pages/version_assets.py _site
touch _site/.nojekyll
python3 scripts/audit_public_artifact.py _site
