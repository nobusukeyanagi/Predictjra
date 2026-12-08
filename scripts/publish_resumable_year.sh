#!/usr/bin/env bash
set -euo pipefail
YEAR="$1"
UPSTREAM="$2"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"; git restore scripts/prediction_logic_candidate.py' EXIT
mkdir -p "$WORK/source"
python -u scripts/resumable_history.py prepare --year "$YEAR" --source "$UPSTREAM" \
  --output "$WORK/source" --manifest "$WORK/manifest.json"
cp scripts/prediction_logic_production.py scripts/prediction_logic_candidate.py
printf '%s\n' '{"days":[]}' > "$WORK/races.json"
python -u scripts/rebuild_history.py \
  --source-root "$WORK/source" --cache-manifest "$WORK/manifest.json" \
  --scope range --start-date "$YEAR-01-01" --end-date "$YEAR-12-31" \
  --data-path "$WORK/races.json" --audit-path "$WORK/audit.json" \
  --pop-model-path "$WORK/popularity.json" --pop-model-bin-path "$WORK/popularity.joblib" \
  --time-baseline-path "$WORK/time-baseline.json" --diagnostic-path "$WORK/diagnostics.json"
# Archive-only results do not promote a model into live use. Preserve poor historical
# performance honestly; the 70% production-model quality floor is not a completeness gate.
python - "$WORK/popularity.json" "$WORK/diagnostics.json" "$WORK/manifest.json" <<'PY'
import json, sys
from pathlib import Path
from scripts import prediction_logic_production as production
model, diag, manifest = [json.loads(Path(p).read_text(encoding="utf-8")) for p in sys.argv[1:]]
assert model["debutRacePolicy"] == production.DEBUT_RACE_POLICY
assert model["features"] == production.FEATURE_COLS
assert model["validation"]["sameDayLabelsUsed"] is False
assert model["validation"]["futureDateLabelsUsed"] is False
assert diag["errorCount"] == 0 and not diag["skippedDates"]
assert diag["targetDates"] == manifest["safeDates"]
print("Historical popularity Top3 overlap:", model["validation"]["meanTop3OverlapRate"])
PY
python scripts/publish_history_archive.py publish \
  --rebuilt "$WORK/races.json" --manifest "$WORK/manifest.json" \
  --output data/history_years --first "$YEAR" --last "$YEAR" \
  --version "${GITHUB_RUN_ID:-local}-${GITHUB_RUN_ATTEMPT:-1}-$YEAR"
# Keep the verified reconstruction manifest alongside the resumable fact checkpoints.
cp "$WORK/manifest.json" "data/history_cache/backfill/$YEAR/reconstruction.json"
git restore scripts/prediction_logic_candidate.py
git add data/history_years "data/history_cache/backfill/$YEAR/reconstruction.json"
git commit -m "Publish complete verified $YEAR JRA historical results and predictions"
for attempt in 1 2 3 4; do
  if git push origin HEAD:main; then
    gh workflow run pages.yml --ref main
    exit 0
  fi
  git fetch origin main
  if ! git rebase origin/main; then git rebase --abort || true; exit 1; fi
  sleep $((attempt * 3))
done
exit 1
