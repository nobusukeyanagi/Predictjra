"""Verify the six active workflow contracts without invoking GitHub or a writer."""
from pathlib import Path
root=Path(__file__).resolve().parents[1]
folder=root/".github/workflows"
expected={"pages":"01 ページ公開","renewal-operational":"02 理論研究","production-replay":"03 予想再構築",
          "update-races":"04 最新データ取得","raw-racing":"05 競走データ補完","maintenance":"06 システム保守"}
actual={p.stem for p in folder.glob("*.yml")}
# One guarded cutover workflow is allowed only for the explicit R267 migration.
assert actual in (set(expected),set(expected)|{"rule-renewal-cutover"})
if "rule-renewal-cutover" in actual:
    cutover=(folder/"rule-renewal-cutover.yml").read_text()
    assert "name: 新研究方式・R267移行準備" in cutover and "schedule:" not in cutover
    assert "renewal_rule_cutover.py activate" in cutover and "retain hold after R266" in cutover
files={k:(folder/(k+".yml")).read_text() for k in expected}
for k,name in expected.items():assert files[k].splitlines()[0]=="name: "+name
for k in ("renewal-operational","update-races"):assert "cron: '17 2,10,18 * * *'" in files[k]
for k in ("raw-racing","maintenance"):assert "cron: '17 20 * * 0'" in files[k]
assert "workflows: ['05 競走データ補完']" in files["production-replay"]
assert "repair_dispatch_gate.py" in files["update-races"] and "repair_origin=true" in files["raw-racing"]
assert "if [[ \"$REPAIR_ORIGIN\" == true ]]; then live=false; fi" in files["update-races"]
assert "health:" in files["update-races"] and "observe:" in files["update-races"]
assert "health:" not in files["raw-racing"]
assert "cron: '*/15 * * * *'" in files["maintenance"]
assert "research-watchdog:" in files["maintenance"] and "recover:" in files["renewal-operational"]
assert "renewal_recovery.sh dispatch" in files["maintenance"] and "renewal_recovery.sh dispatch" in files["renewal-operational"]
assert "inputs.recovery_mode != 'fresh'" in files["renewal-operational"]
assert "inputs.mode == 'preflight'" in files["maintenance"]
assert "test_renewal_coordinator_real.py" in files["maintenance"]
for k,s in files.items():
    assert "gh workflow run research-extension.yml" not in s,k
    assert "gh workflow run logic-lab.yml" not in s,k
print("PASS final six workflows, schedules, dispatch, bounded retry and maintenance")
