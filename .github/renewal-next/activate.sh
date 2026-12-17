#!/usr/bin/env bash
set -euo pipefail
base=data/history_cache/continuous_lab
round="$(jq -er .round "$base/state.json")"
jq -e --argjson n "$round" '.renewalOperationalReady == true and (.pauseAfterRound == null or .pauseAfterRound >= $n)' scripts/research_maintenance.json >/dev/null || exit 0
[[ "$round" -ge 296 && ! -e "$base/renewal_sessions/$round/plan.json.gz" && ! -e "$base/rounds/$round/report.json" ]] || { echo "Frozen round; defer parent reselection"; exit 0; }
git diff --quiet && git diff --cached --quiet
mapfile -t entries <<'EOF'
5c8f0d06fc932bdcec63ea4ab2f8dd37cbdbc85c scripts/core/renewal_layout.py
67a5c8c6d699208dadda0dfd9abf30cc3ac65770 scripts/core/renewal_rule_boundary_v2.py
9f0bc53065102abdd67df0cd7593c23753b9dc84 scripts/test_renewal_layout.py
f70f625da7e9bd3be71d3ef6ae6940dc3cd1815c scripts/build_lab_dashboard.py
64519aa7a06bb07f4f87e44cdf0dd95759ebca5b logic-lab.js
a45fd3c5ee23c90e9435561ef11955919b09bf39 logic-lab.html
7190754567bbdf80b7e5074c21bd496bbdba72d3 scripts/test_browser.cjs
EOF
for entry in "${entries[@]}"; do
  read -r sha path <<< "$entry"
  [[ "$(git hash-object "$path")" == "$sha" ]] || { echo "::error::Staged parent reselection source changed: $path"; exit 1; }
done
for entry in "${entries[@]}"; do
  read -r sha path <<< "$entry"
  cp ".github/renewal-next/payload/$path" "$path"
done
sed -i "s/PARENT_RESELECTION_START=__ACTIVATION_ROUND__/PARENT_RESELECTION_START=$round/" scripts/core/renewal_layout.py
python -m py_compile scripts/core/renewal_layout.py scripts/core/renewal_rule_boundary_v2.py scripts/build_lab_dashboard.py
python scripts/test_renewal_layout.py
python scripts/test_renewal_single_lineage.py
python scripts/test_renewal_allocation.py
bash .github/pages/preflight.sh
git add scripts/core/renewal_layout.py scripts/core/renewal_rule_boundary_v2.py scripts/test_renewal_layout.py scripts/build_lab_dashboard.py logic-lab.js logic-lab.html scripts/test_browser.cjs
git rm -r .github/renewal-next
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git commit -m "Activate unrestricted nine-model parent reselection at L$round"
bash scripts/push_renewal_transaction.sh plan "$round"
echo "PASS parent reselection active for L$round finalization"
