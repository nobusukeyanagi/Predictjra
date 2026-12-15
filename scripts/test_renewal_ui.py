from pathlib import Path
import json,re
root=Path(__file__).resolve().parents[1]
html=(root/"logic-lab.html").read_text()
js=(root/"logic-lab.js").read_text()
policy=html.split("<h3>6. 研究方針の変更履歴</h3>")[0].split('<section class="lab-panel lab-policy">')[1]
history=html.split("<h3>6. 研究方針の変更履歴</h3>")[1].split("<h3>7.")[0]
assert "既存理論" not in policy and "拡張理論" not in policy
assert history.index("R0　")<history.index("R1　") and "既存理論" in history and "拡張理論" in history
assert "R201　5か年・3区分・3ヒート制" in history
assert not re.search(r'<span class="lab-history-effect">期待する効果[　 ]',history)
assert len(re.findall(r'<span class="lab-history-effect">[^<]+</span>',history))==10
assert "右3列" in html and "R200以前は―" in html
assert "現在の親モデル" in html and "独自性" in html
assert "RENEWAL_GROUPS" in js and "h.round>=201" in js
assert len(re.findall(r'id="[^"]+"',html))==len(set(re.findall(r'id="[^"]+"',html)))
d=json.loads((root/"scripts/research_maintenance.json").read_text())
assert d["pauseAfterRound"]==200 and d["renewalOperationalReady"] is False
print("PASS staged renewal UI policy, legacy history and maintenance guard")
