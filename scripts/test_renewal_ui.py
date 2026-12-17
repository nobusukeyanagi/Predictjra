from pathlib import Path
import json,re
root=Path(__file__).resolve().parents[1]
html=(root/"logic-lab.html").read_text()
js=(root/"logic-lab.js").read_text()
def panel(id):
    return html.split(f'id="{id}">',1)[1].split("</section>",1)[0]
policy=panel("lab-research-policy")
operation=panel("lab-system-operation")
history=panel("lab-policy-history")
assert html.index('id="lab-research-policy"')<html.index('id="lab-system-operation"')<html.index('id="lab-policy-history"')
assert re.findall(r"<h3>([^<]+)</h3>",policy)==["1. 研究期間と判定期間","2. 評価方法と比較対象","3. 理論の生成と検証","4. 親モデルの選定と更新","5. 採用判定と予想公開"]
assert re.findall(r"<h3>([^<]+)</h3>",operation)==["1. 競走データの取得・検証・補完","2. 実行プログラムと処理の流れ"]
assert "<h2>研究方針の変更履歴</h2>" in history
assert 'id="lab-raw-racing"' in operation and 'class="lab-program-flow"' not in operation
assert "<h3>3. 理論の生成と検証</h3>\n<p>理論とは、" in policy
assert "既存理論" not in policy and "拡張理論" not in policy
assert history.index("L0　")<history.index("L1　") and "既存理論" in history and "拡張理論" in history
assert "<dt>既存理論</dt>" not in history and "<dt>拡張理論</dt>" not in history
assert "既存理論とした。</p>" in history.split("L1　")[0]
assert "拡張理論を導入した。" in history.split("L1　")[1].split("L16　")[0]
assert "L201　5か年・3区分・3ヒート制" in history
assert not re.search(r'<span class="lab-history-effect">期待する効果[　 ]',history)
effects=re.findall(r'<span class="lab-history-effect">([^<]+)</span>',history)
assert len(effects)==14 and all(effect.endswith("期待した。") for effect in effects)
assert 'id="lab-policy-history-single" data-policy-round="281"' in history
assert "L281　ヒート制廃止" in history
assert "ヒート制を廃止し、L279終了時点のヒートAの親モデル・親ルールを引き継いだ。" in history
assert html.count('class="lab-parent-table') == 1
assert "現在の親モデル・親ルール" in html
assert '<th rowspan="2">項目</th>' in html and html.count('<th>番号</th>') == 3
assert "singleLineageStart" in js and "renderParentRules" not in js
assert "lab-history-note" not in html and "右3列は各研究区分の判定評価の中央値。" not in html
history_table=html.split('<table class="lab-history-table">',1)[1].split('</table>',1)[0]
assert '<col span="10">' in history_table
assert re.findall(r'<th>([^<]+)</th>',history_table)==["選出理論","採用判定","研究評価","判定評価","総合評価","継承中央値","進化中央値","育成中央値","探索中央値","所要時間"]
assert "現在の親モデル" in html and "独自性" in html
assert "RENEWAL_GROUPS" in js and "h.round>=201" in js
assert "displayResearch" in js and "placeholder||!subset.length" in js
# Current single-lineage parent table replaces the retired heat label.
assert "lab-heat-label" not in js
assert "for(const kind of ['親モデル','親ルール'])" in js
assert "const title=single?kind:kind+' '+heat;" in js
assert "lab-parent-category" in js and "lab-heat-active" not in js
assert 'id="lab-parent-rule-section"' not in html
assert 'id="lab-parent-pools"' in html
assert "研究期間・全期間の集計はラウンドの実績期間" not in js and "未検証年は―。" not in js
assert len(re.findall(r'id="[^"]+"',html))==len(set(re.findall(r'id="[^"]+"',html)))
d=json.loads((root/"scripts/research_maintenance.json").read_text())
# UI regression also runs after explicit operational activation. The dedicated
# acceptance-hold job verifies the actual R200 double lock before activation.
assert "pauseAfterRound" in d and (d["pauseAfterRound"] is None or (type(d["pauseAfterRound"]) is int and d["pauseAfterRound"]>=1))
assert type(d["renewalOperationalReady"]) is bool
print("PASS staged renewal UI policy, legacy history and maintenance guard")

assert re.findall(r'<strong class="lab-cycle-count">([^<]+)</strong>',html)==["継承36理論","進化36理論","育成0～24理論","探索12～36理論"]
