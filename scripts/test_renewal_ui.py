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
assert history.index("R0　")<history.index("R1　") and "既存理論" in history and "拡張理論" in history
assert "<dt>既存理論</dt>" not in history and "<dt>拡張理論</dt>" not in history
assert "既存理論とした。</p>" in history.split("R1　")[0]
assert "拡張理論を導入した。" in history.split("R1　")[1].split("R16　")[0]
assert "R201　5か年・3区分・3ヒート制" in history
assert not re.search(r'<span class="lab-history-effect">期待する効果[　 ]',history)
assert "<br" not in history, "policy history must not insert extra line breaks"
assert not re.search(r'\s+<span class="lab-history-effect">',history), "effects must follow the preceding sentence directly"
effects=re.findall(r'<span class="lab-history-effect">([^<]+)</span>',history)
assert effects and all(effect.endswith("期待した。") for effect in effects)
for entry in re.findall(r'<p\b[^>]*>(.*?)</p>',history,re.S):
    if re.match(r'\s*<strong[^>]*>R0[　 ]',entry):continue
    assert entry.count('class="lab-history-effect"')==1,entry[:100]
assert 'id="lab-policy-history-single" data-policy-round="281"' in history
assert "R281　ヒート制廃止" in history
assert "ヒート制を廃止し、R279終了時点のヒートAの親モデル・親ルールを引き継いだ。" in history
assert html.count('class="lab-parent-table') == 1
assert "<h2>親モデル</h2>" in html
# Use the rendered header as the column contract; do not duplicate UI labels
# or fixed header-row counts in this static check.
def table_header_width(name):
    table=html.split('<table class="'+name,1)[1].split('</table>',1)[0]
    cols=table.split('<colgroup>',1)[1].split('</colgroup>',1)[0]
    width=sum(int(re.search(r'\bspan="(\d+)"',c).group(1)) if re.search(r'\bspan="(\d+)"',c) else 1
              for c in re.findall(r'<col\b[^>]*>',cols))
    header=table.split('<thead>',1)[1].split('</thead>',1)[0]
    rows=re.findall(r'<tr\b[^>]*>(.*?)</tr>',header,re.S)
    occupied={}
    for i,row in enumerate(rows):
        j=0
        for attrs in re.findall(r'<th\b([^>]*)>',row):
            while (i,j) in occupied:j+=1
            span=lambda key:int(re.search(r'\b'+key+r'="(\d+)"',attrs).group(1)) if re.search(r'\b'+key+r'="(\d+)"',attrs) else 1
            for r in range(i,i+span("rowspan")):
                for c in range(j,j+span("colspan")):
                    assert (r,c) not in occupied,(name,"overlapping header")
                    occupied[r,c]=True
            j+=span("colspan")
    assert width>0 and set(occupied)=={(r,c) for r in range(len(rows)) for c in range(width)},(name,"header/colgroup mismatch")
    return width,header

for table_name in ("lab-parent-table","lab-candidate-table","lab-history-table"):
    width,header=table_header_width(table_name)
    if table_name=="lab-parent-table":
        assert width==10 and re.findall(r"<th[^>]*>([^<]+)</th>",header)==["モデル区分"]+["理論番号","研究評価","判定評価"]*3
    if table_name=="lab-candidate-table":
        assert width==10 and "<button" not in header
        assert re.findall(r"<th[^>]*>([^<]+)</th>",header)==["理論番号","研究評価","研究順位","判定評価","判定順位","総合評価","総合順位","モデル区分","モデル役割","ルール"]
assert 'id="lab-evaluation"' in html and html.index('id="lab-evaluation"')<html.index('id="lab-more"')
assert "lab-candidate-sort" not in html and "lab-distribution-toggle" not in js
assert "singleLineageStart" in js and "renderParentRules" not in js
assert "lab-history-note" not in html and "右3列は各研究区分の判定評価の中央値。" not in html
history_table=html.split('<table class="lab-history-table">',1)[1].split('</table>',1)[0]
assert "育成中央値" in history_table
assert "<h2>親モデル</h2>" in html and "独自性" in html
assert "RENEWAL_GROUPS" in js and "h.round>=201" in js
assert "displayResearch" in js and "placeholder||!subset.length" in js
# Current single-lineage parent table replaces the retired heat label.
assert "lab-heat-label" not in js
assert all(label in js for label in ("継承","育成・探索","進化"))
assert "previousModels" in js and "lab-parent-retired" in js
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

assert re.findall(r'<strong class="lab-cycle-count">([^<]+)</strong>',html)==["継承36理論","進化36理論","育成60理論","探索12理論"]
