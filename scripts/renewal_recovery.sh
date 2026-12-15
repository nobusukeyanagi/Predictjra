#!/usr/bin/env bash
# Recovery never modifies a confirmed report, adoption, state pointer, or stop switch.
set -euo pipefail
base=data/history_cache/continuous_lab
action="${1:?dispatch or prepare}"
round="$(jq -er '.round | select(type == "number" and . >= 201 and . == floor)' "$base/state.json")" || { echo "No operational round"; exit 0; }
active() {
  jq -e --argjson n "$round" '.renewalOperationalReady == true and (.pauseAfterRound == null or ((.pauseAfterRound|type) == "number" and .pauseAfterRound >= $n))' scripts/research_maintenance.json >/dev/null
}
if [[ "$action" == prepare ]]; then
  mode="${RECOVERY_MODE:-resume}"
  target="${RECOVERY_ROUND:-}"
  source="${RECOVERY_SOURCE_RUN:-}"
  if [[ -n "$target" && "$target" != "$round" ]]; then
    echo "Stale recovery: R$target is no longer current"
    echo "proceed=false" >> "$GITHUB_OUTPUT"
    exit 0
  fi
  echo "proceed=true" >> "$GITHUB_OUTPUT"
  active || exit 0
  [[ "$mode" == resume ]] && exit 0
  [[ "$mode" == fresh || "$mode" == replan ]] || exit 1
  [[ "$target" == "$round" && "$source" =~ ^[0-9]+$ ]] || exit 1
  # Only the currently uncommitted round may be invalidated.
  [[ "$(jq -er '.round' "$base/latest.json")" == "$((round-1))" ]]
  [[ ! -e "$base/rounds/$round/report.json" ]]
  session="$base/renewal_sessions/$round"
  archive="$base/renewal_failed_attempts/$round/recovery-$source"
  [[ -f "$session/plan.json.gz" ]] || exit 0
  [[ ! -e "$archive" ]] || { echo "Recovery evidence already preserved"; exit 0; }
  if [[ "$mode" == replan ]]; then
    # Never replace an unchanged immutable plan on a mere failed retry.
    if ! PYTHONPATH=scripts python - "$session/plan.json.gz" <<'PY'
import sys
from pathlib import Path
from core.renewal_envelope import read_envelope
from core.research_runtime import identity
from core.json_io import read_json
root=Path.cwd()
plan=read_envelope(Path(sys.argv[1]))
event=read_json(root/"data/history_cache/continuous_lab/promotion/production.json")["events"][-1]
assert plan["runtime"]!=identity(root) or plan["incumbentEvent"]!=event, "No actual runtime or incumbent change"
PY
    then
      echo "::warning::Replan not justified; preserve frozen plan"
      exit 0
    fi
    mkdir -p "$(dirname "$archive")"
    git mv "$session" "$archive"
  else
    # Exact same frozen plan; all suspect results are preserved, then recomputed.
    mkdir -p "$archive"
    cp "$session/plan.json.gz" "$archive/plan.json.gz"
    for part in workers boundary.json.gz handoff.json.gz; do
      if [[ -e "$session/$part" ]]; then git mv "$session/$part" "$archive/$part"; fi
    done
    git add "$archive/plan.json.gz"
  fi
  git config user.name "github-actions[bot]"
  git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
  git commit -m "Preserve unconfirmed R$round evidence for $mode recovery ($source)"
  bash scripts/push_renewal_transaction.sh partial "$round"
  exit 0
fi
[[ "$action" == dispatch ]] || exit 1
active || { echo "Explicit research hold respected"; exit 0; }
self="${2:-0}"
[[ "$self" =~ ^[0-9]+$ ]] || exit 1
runs="$(gh run list --workflow renewal-operational.yml --branch main --limit 20 --json databaseId,status,conclusion)"
# Do not compete with an already running or queued research workflow.
if jq -e --argjson self "$self" 'any(.[]; .databaseId != $self and .status != "completed")' <<< "$runs" >/dev/null; then
  echo "Research already active or queued"; exit 0
fi
# Cap automatic immediate retries: two failed retries after the original.
# A subsequent successful round resets the streak; the original 8-hour
# scheduler remains as a slow fallback, and persistent faults need diagnosis.
failures="$(jq -r --argjson self "$self" 'reduce .[] as $r ({count:0,done:false}; if .done then . elif $r.databaseId == $self or ($r.conclusion|IN("failure","timed_out","startup_failure","action_required")) then .count += 1 elif $r.conclusion == "success" then .done=true else . end) | .count' <<< "$runs")"
if (( failures >= 3 )); then
  echo "::warning::R$round repeated failure ($failures); diagnosis required; no tight retry loop"
  exit 0
fi
source="$self"
if [[ "$source" == 0 ]]; then source="$(jq -r '.[0].databaseId // 0' <<< "$runs")"; fi
mode=resume
logs="$(mktemp)"
trap 'rm -f "$logs"' EXIT
if [[ "$source" != 0 ]]; then
  jobs="$(gh api "repos/$GH_REPO/actions/runs/$source/jobs?per_page=100" --jq '.jobs[] | select(.conclusion=="failure" or .conclusion=="timed_out") | .id' || true)"
  while read -r job; do
    [[ "$job" =~ ^[0-9]+$ ]] || continue
    gh api "repos/$GH_REPO/actions/jobs/$job/logs" >> "$logs" 2>/dev/null || true
  done <<< "$jobs"
fi
if grep -Eq 'research/replay prediction mismatch|research/replay coverage or settlement mismatch|conflicting valid checkpoint|different worker input|different race coverage or snapshot' "$logs"; then
  mode=fresh
elif grep -Eq 'frozen operational plan requires exact source runtime|incumbent changed inside immutable plan|adopted theory changed' "$logs"; then
  mode=replan
fi
# Check live main again immediately before dispatch; never remove a hold.
git fetch --no-tags origin main
live="$(git show FETCH_HEAD:scripts/research_maintenance.json)"
live_round="$(git show "FETCH_HEAD:$base/state.json" | jq -er .round)"
[[ "$live_round" == "$round" ]] || { echo "Round advanced; no recovery dispatch"; exit 0; }
jq -e --argjson n "$round" '.renewalOperationalReady == true and (.pauseAfterRound == null or ((.pauseAfterRound|type) == "number" and .pauseAfterRound >= $n))' <<< "$live" >/dev/null || exit 0
# Recheck queued runs to close the most common dispatch race; workflow-level
# concurrency also prevents simultaneous canonical research transactions.
if gh run list --workflow renewal-operational.yml --branch main --limit 20 --json databaseId,status | jq -e --argjson self "$self" 'any(.[]; .databaseId != $self and .status != "completed")' >/dev/null; then
  echo "Another recovery already queued"; exit 0
fi
echo "R$round automatic recovery: $mode, failure streak=$failures, source=$source"
for delay in 0 5 15; do
  sleep "$delay"
  if gh workflow run renewal-operational.yml --ref main -f recovery_mode="$mode" -f recovery_round="$round" -f recovery_source_run="$source"; then exit 0; fi
done
exit 1
