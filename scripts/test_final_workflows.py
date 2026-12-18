"""Verify the six active workflow contracts without invoking GitHub or a writer."""
from pathlib import Path
root=Path(__file__).resolve().parents[1]
folder=root/".github/workflows"
expected={"pages":"01 ページ公開","renewal-operational":"02 理論研究","production-replay":"03 予想再構築",
          "update-races":"04 最新データ取得","raw-racing":"05 競走データ補完","maintenance":"06 システム保守"}
assert {p.stem for p in folder.glob("*.yml")}==set(expected)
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
# Each recovery-sensitive cache must bypass both clean recomputation modes.
renewal=files["renewal-operational"]
assert "recovery_mode: ${{ steps.recovery.outputs.mode }}" in renewal
for key,mode in (
    ("id: generation_restore", "steps.recovery.outputs.mode"),
    ("id: model_cache", "needs.prepare.outputs.recovery_mode"),
    ("id: shared_restore", "needs.prepare.outputs.recovery_mode"),
    ("name: Restore shared preparation scores for cold models", "needs.prepare.outputs.recovery_mode"),
    ("name: Seed only matching annual score files", "needs.prepare.outputs.recovery_mode"),
    ("id: control_restore", "needs.prepare.outputs.recovery_mode"),
):
    condition=renewal.split(key+"\n",1)[1].splitlines()[0].strip()
    assert condition.startswith("if: "),key
    assert all(f"{mode} != '{m}'" in condition for m in ("fresh","replan")),key
assert "inputs.mode == 'preflight'" in files["maintenance"]
assert "test_renewal_completed_real.py" in files["maintenance"]
assert "persist-credentials: false" in files["maintenance"].split("\n  preflight:\n",1)[1]
for k,s in files.items():
    assert "gh workflow run research-extension.yml" not in s,k
    assert "gh workflow run logic-lab.yml" not in s,k
print("PASS final six workflows, schedules, dispatch, bounded retry and maintenance")
