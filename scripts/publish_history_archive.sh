#!/usr/bin/env bash
set -euo pipefail
FIRST="$1"
LAST="$2"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$WORK/source"
python scripts/publish_history_archive.py restore --cache data/history_cache --output "$WORK/facts.tar.gz"
tar -xzf "$WORK/facts.tar.gz" -C "$WORK/source"
# Use the current approved prediction logic for this reconstruction. Never promote
# the candidate or overwrite the live JSON/model files.
cp scripts/prediction_logic_production.py scripts/prediction_logic_candidate.py
printf '%s\n' '{"days":[]}' > "$WORK/races.json"
python -u scripts/rebuild_history.py \
  --source-root "$WORK/source" \
  --cache-manifest data/history_cache/manifest.json \
  --scope range --start-date "$FIRST-01-01" --end-date "$LAST-12-31" \
  --data-path "$WORK/races.json" --audit-path "$WORK/audit.json" \
  --pop-model-path "$WORK/popularity.json" --pop-model-bin-path "$WORK/popularity.joblib" \
  --time-baseline-path "$WORK/time-baseline.json" --diagnostic-path "$WORK/diagnostics.json"
python scripts/test_popularity_v54.py --metadata-path "$WORK/popularity.json" --model-path "$WORK/popularity.joblib" --require-policy
python scripts/publish_history_archive.py publish \
  --rebuilt "$WORK/races.json" --manifest data/history_cache/manifest.json \
  --output data/history_years --first "$FIRST" --last "$LAST" \
  --version "${GITHUB_RUN_ID:-local}-${GITHUB_RUN_ATTEMPT:-1}-$FIRST"
git restore scripts/prediction_logic_candidate.py
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git add data/history_years
if git diff --cached --quiet; then
  echo "Archive unchanged."
else
  git commit -m "Publish validated historical JRA predictions $FIRST-$LAST"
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
fi
gh workflow run pages.yml --ref main
