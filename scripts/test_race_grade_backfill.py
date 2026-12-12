from race_grade_backfill import grade, parse, known, verified_grade

assert grade("３歳以上３勝クラス(1600万下)")=="3勝"
assert grade("ラピスラズリステークス L 3歳以上オープン")=="L"
assert grade("J・GⅢ 障害オープン")=="JGIII"
assert grade("サラ系3歳上1000万円以下")=="2勝"
assert grade("メイクデビュー中山")=="新"
assert grade("南総ステークス") is None
assert known({"modelMeta":{"indexDetail":{"raceConditions":{"raceClass":"1勝クラス"}}}})=="1勝"
assert known({"raceGrade":"新","raceName":"メイクデビュー中山"})=="新"
assert known({"raceGrade":"未","raceName":"競走"})=="未"
assert known({"raceGrade":"L","raceClass":"オープン"})=="L"
assert known({"raceClass":"2勝クラス","raceGrade":"3勝"}) is None
assert verified_grade({"grade":"L","date":"2026-12-06"},"2026-12-06")=="L"
assert verified_grade({"grade":"L","date":"2026-12-06"},"2026-12-07") is None
assert verified_grade({"grade":"不明","date":"2026-12-06"},"2026-12-06") is None
html="""<h2>2026年12月6日（日）</h2><table>
<tr><td>9R</td><td><a href="/keiba/race/index/2606050209">南総ステークス</a>3歳以上3勝クラス</td></tr>
<tr><td>10R</td><td><a href="/keiba/race/result/2606050210">市川ステークス</a>3歳以上3勝クラス</td></tr>
<tr><td>11R</td><td><a href="/keiba/race/index/2606050211">ラピスラズリステークス<img alt="L"></a>3歳以上オープン</td></tr>
<tr><td><a href="/keiba/race/index/2608050211">別開催 GIII</a></td></tr>
</table>"""
assert parse(html,"26060502","2026-12-06")=={"202606050209":"3勝","202606050210":"3勝","202606050211":"L"}
assert parse(html,"26060502","2026-12-07")=={}
print("Grade normalization and exact meeting identity tests: OK")

from race_grade_backfill import grade_revision
assert grade_revision({"b":{"grade":"L"},"a":{"grade":"GI"}})==grade_revision({"a":{"grade":"GI"},"b":{"grade":"L"}})
assert grade_revision({})!=grade_revision({"a":{"grade":"GI"}})
print("PASS deterministic grade publication revision")

from race_grade_backfill import meeting_outcome, compare_grade
assert meeting_outcome(["a","b"],{"a":"L"})=="partial"
assert meeting_outcome(["a"],{"a":"GI"})=="complete"
assert meeting_outcome(["a"],{})=="parse_empty"
assert meeting_outcome(["a"],{"b":"GI"})=="no_missing_match"
assert meeting_outcome(["a"],{},"timeout")=="fetch_error"
assert compare_grade("GI","OP","OP")==("GI",[])
assert compare_grade("GI","GII","OP")==("GI",[{"source":"verified","grade":"GII"}])
assert compare_grade(None,"3勝","2勝")==("3勝",[{"source":"existing","grade":"2勝"}])
print("PASS grade source outcome classification and disagreement audit")

from build_lab_dashboard import round_summary
g={"median":80,"best":90,"spread":15,"check":70,"gaps":{"2022年三連単":-10}}
past=[{"round":i,"snapshot":"same","groups":{"selection-evolve":g}} for i in range(1,5)]
current={"round":5,"snapshot":"same","groups":{"selection-evolve":{**g,"median":83,"best":92,"check":72,"gaps":{"2022年三連単":-12}}}}
summary=round_summary(current,past)
assert "3.00ポイント上昇" in summary and "2022年三連単" in summary
assert len(summary)<=350 and "採用には" not in summary and "96理論" not in summary
assert "比較できる" in round_summary({**current,"snapshot":"different"},past)
print("PASS round summary uses comparable actual data")
