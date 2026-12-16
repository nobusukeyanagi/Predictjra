#!/usr/bin/env bash
# Exercise the actual push guard with local bare repositories; no external writes.
set -euo pipefail
guard="$(pwd)/scripts/push_renewal_transaction.sh"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
base=data/history_cache/continuous_lab
run_case() (
  local name="$1" concurrent="$2" expected="$3" mode="$4"
  cd "$tmp"
  git init -q --bare --initial-branch=main "$name.git"
  git clone -q "$name.git" "$name-a" 2>/dev/null
  cd "$name-a"
  git config user.name test; git config user.email test@example.invalid
  mkdir -p scripts "$base/renewal_sessions/269" "$base/promotion"
  for p in scripts/test_browser.cjs scripts/test_renewal_ui.py scripts/test_current_ui.py scripts/test_public_rounds.py scripts/core.py scripts/research_maintenance.json "$base/state.json" "$base/promotion/production.json"; do echo initial > "$p"; done
  git add .; git commit -qm initial; git push -q origin main
  cd "$tmp"; git clone -q "$name.git" "$name-b"
  cd "$name-b"; git config user.name test; git config user.email test@example.invalid
  echo changed >> "$concurrent"; git add .; git commit -qm concurrent; git push -q origin main
  cd "$tmp/$name-a"
  echo frozen > "$base/renewal_sessions/269/plan.json.gz"
  git add .; git commit -qm freeze
  if bash "$guard" "$mode" 269 > "$tmp/$name.log" 2>&1; then
    [[ "$expected" == allow ]] || { cat "$tmp/$name.log"; exit 1; }
    git fetch -q origin main
    git show "FETCH_HEAD:$base/renewal_sessions/269/plan.json.gz" | grep -qx frozen
    git show "FETCH_HEAD:$concurrent" | grep -qx changed
  else
    [[ "$expected" == block ]] || { cat "$tmp/$name.log"; exit 1; }
    grep -q 'Renewal dependencies changed' "$tmp/$name.log"
  fi
  echo "PASS transaction guard: $name"
)
run_case ui-browser scripts/test_browser.cjs allow plan
run_case ui-policy scripts/test_renewal_ui.py allow final
run_case ui-current scripts/test_current_ui.py allow partial
run_case ui-public scripts/test_public_rounds.py allow plan
run_case runtime scripts/core.py block plan
run_case maintenance scripts/research_maintenance.json block plan
run_case state "$base/state.json" block final
run_case promotion "$base/promotion/production.json" block final
