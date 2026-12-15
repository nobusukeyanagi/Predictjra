"""Raw facts and strictly earlier-date feature checks."""
import raw_racing_data as raw
from raw_racing_research import features
race={"raceId":"202601010101","horseNames":{"1":"馬A","2":"馬B","3":"馬C"},"horseCount":3,"result":{"places":[[1],[2],[3]]}}
rows=raw.normalize([{"race_id":race["raceId"],"date":"2026-01-01","horse_number":n,"horse_name":name,"finish_position":n,"horse_id":100+n} for n,name in enumerate(["馬A","馬B","馬C"],1)])
assert raw.validate(rows,race,"2026-01-01")==rows
assert raw.missing(rows,race)["time"]==3
r={};raw.merge(r,rows,"archive")
extra={k:dict(v,time="1:23.4") for k,v in rows.items()}
raw.merge(r,extra,"second")
assert r["rows"]["1"]["time"]=="1:23.4" and len(r["sources"])==2
raw.merge(r,{"1":dict(extra["1"],time="1:24.0")},"third")
assert "1:time" in r["conflicts"] and r["rows"]["1"]["time"]=="1:23.4"
f=features("2026-01-02",race,{"no":1,"name":"馬A"},{"馬A":[r["rows"]["1"]]})
assert len(f)==82 and f[6]==1
try:features("2026-01-01",race,{"no":1,"name":"馬A"},{"馬A":[r["rows"]["1"]]})
except AssertionError:pass
else:raise AssertionError("same-day result leaked")
print("PASS raw result reconciliation, coverage and strictly past features")

from raw_racing_research import configuration,policy_grid,feature_subset,market_proxy,select,score
import numpy as np
assert len(policy_grid())==24
assert configuration(1)==configuration(1)
assert len(feature_subset(f,"form"))==72
assert len(feature_subset(f,"speed"))==57
assert abs(sum(market_proxy([f,f]))-1)<1e-8
hs=[{"no":i} for i in range(1,7)]
pred={"axes":[1,2],"opponents":[3,4]}
for policy in policy_grid():
    p=select(hs,np.array([.3,.25,.2,.15,.07,.03]),np.array([.8,.7,.6,.5,.4,.3]),np.ones(6)/6,pred,policy)
    assert len(set(p["axes"]+p["opponents"]))==4+policy["delta"]
print("PASS continuous raw candidate policies and feature sets")

import index_research as ix
from random import Random
c=ix.settings(Random(8));ctx=ix.Context()
valid=[dict(v,time="1:34.2",distance_m="1600",surface="芝",passing_order="3-2",last_3f="34.2") for v in rows.values()]
enriched=ctx.enrich(valid,"2026-01-01")
assert all(np.isnan(v["_ref"][0]) for v in enriched)
for _ in range(5):ctx.update(enriched)
assert np.isfinite(ctx.reference(valid[0])[0])
hist={"馬A":[enriched[0]]}
assert len(ix.recalculate("2026-01-02",race,[{"no":1,"name":"馬A"}],hist,c,raw.name)[0])==12
try:ix.recalculate("2026-01-01",race,[{"no":1,"name":"馬A"}],hist,c,raw.name)
except AssertionError:pass
else:raise AssertionError("same-day recalculated index leaked")
assert len(ix.existing({"recent":["50/60/70"]}))==22
print("PASS variable index formulas and past-only course references")

# A backlog is eligible immediately unless that race was attempted in the last six hours.
from datetime import datetime,timezone,timedelta
at=datetime(2026,12,10,5,0,tzinfo=timezone.utc)
assert raw.retry_due({},at)==at
assert raw.retry_due({"lastAttempt":"invalid"},at)==at
assert raw.retry_due({"lastAttempt":(at-timedelta(hours=6)).isoformat()},at)==at
assert raw.retry_due({"lastAttempt":(at-timedelta(hours=1)).isoformat()},at)==at+timedelta(hours=5)
print("PASS per-race retry cooldown")

condition_record={"rows":{"1":{"track_condition":"稍重"},"2":{"track_condition":""},"3":{}}}
assert raw.fill_race_track_condition(condition_record)==2
assert all(v["track_condition"]=="稍重" for v in condition_record["rows"].values())
assert raw.fill_race_track_condition({"rows":{"1":{"track_condition":"良"},"2":{"track_condition":"重"},"3":{}}})==0
print("PASS race-level condition propagation without guessing")

# A targeted result header must verify all race identity and course components.
header="11R 2022年12月11日(日) 6回阪神4日 15:40発走 阪神ジュベナイルフィリーズ GI 芝・右・外 1600m 天気： 晴 馬場： 良 2歳 オープン 本賞金：6500万円"
track_rows={"1":{"surface":"芝","distance_m":"1600"}}
assert raw.parse_track_condition(header,"202209060411","2022-12-11",track_rows)=="良"
for wrong in (header.replace("6回阪神4日","6回阪神3日"),header.replace("1600m","1800m"),header.replace("馬場： 良","馬場： 不明"),header.replace("11R","10R")):
    try:raw.parse_track_condition(wrong,"202209060411","2022-12-11",track_rows)
    except ValueError:pass
    else:raise AssertionError("accepted wrong race or course")
obstacle_header="4R 2023年4月30日（日） 1回新潟2日 11:20発走 サラ系障害4歳上未勝利 障害・芝・外→内 2890m 天気：曇 馬場：重 障害4歳以上 未勝利 本賞金：790万円"
obstacle_rows={"1":{"surface":"障","distance_m":"2890"}}
assert raw.parse_track_condition(obstacle_header,"202304010204","2023-04-30",obstacle_rows)=="重"
for wrong in (obstacle_header.replace("2890m","2850m"),obstacle_header.replace("1回新潟2日","1回新潟1日")):
    try:raw.parse_track_condition(wrong,"202304010204","2023-04-30",obstacle_rows)
    except ValueError:pass
    else:raise AssertionError("incorrect obstacle result accepted")
print("PASS targeted track-condition identity and course validation")

# Official corrections are narrowly scoped, identity-checked, and durable.
fixes=raw.load(raw.ROOT/"scripts/jra/official_raw_corrections.json",[])
assert len(fixes)==2
for fix in fixes:
    n=fix["horseNo"];key=n+":last_3f"
    rec={"rows":{n:{"race_id":fix["raceId"],"date":fix["date"],"horse_name":fix["horseName"],"time":fix["time"],"last_3f":"40.0"}},"conflicts":[key,n+":time"]}
    assert not raw.apply_official_correction(rec,fix,fix["raceId"],"2022-01-01")
    assert raw.apply_official_correction(rec,fix,fix["raceId"],fix["date"])
    assert rec["conflicts"]==[n+":time"] and rec["rows"][n]["last_3f"]==fix["value"]
    assert rec["verifiedFields"][key]["previous"]=="40.0"
    raw.merge(rec,{n:{"last_3f":"40.0"}},"other")
    assert rec["conflicts"]==[n+":time"] and rec["rows"][n]["last_3f"]==fix["value"]
    assert raw.apply_official_correction(rec,fix,fix["raceId"],fix["date"])
    assert rec["verifiedFields"][key]["previous"]=="40.0"
print("PASS official correction identity, audit evidence, and repeat safety")

# Source ranking requires comparable evidence and never removes a fallback.
d={"version":1}
for _ in range(12):
    raw.record_source_outcome(d,"track","sportsnavi",10,10,.5)
    raw.record_source_outcome(d,"track","netkeiba",10,0,.8)
assert raw.source_order(d,"track")==("netkeiba","sportsnavi")
assert raw.source_order(d,"full")==("sportsnavi","netkeiba")
assert raw.source_order(d,"conflict")==("sportsnavi","netkeiba")
assert raw.source_error_kind(ValueError("race ID/date mismatch"))=="identity_conflict"
assert raw.source_error_kind(ValueError("result header condition unavailable"))=="parse_error"
assert raw.source_error_kind(RuntimeError("HTTP 429 rate limited"))=="access_restricted"
assert raw.archive_scan_needed({}, "a")
assert not raw.archive_scan_needed({"archiveScanRevision":"a","archiveScanVersion":raw.ARCHIVE_SCAN_VERSION},"a")
assert raw.archive_scan_needed({"archiveScanRevision":"a","archiveScanVersion":raw.ARCHIVE_SCAN_VERSION},"b")
from unittest.mock import patch,MagicMock
frame=MagicMock();frame.to_dict.return_value=[{"race_id":race["raceId"],"date":"2026-01-01","horse_number":n,"horse_name":name,"finish_position":n,"horse_id":100+n,"track_condition":"良"} for n,name in enumerate(["馬A","馬B","馬C"],1)]
from copy import deepcopy
rec={"rows":deepcopy(rows)}
with patch.object(raw,"sportsnavi_html",return_value=("same-page","https://sports.yahoo.co.jp/test")) as fetch, patch.object(raw,"apply_track_header",side_effect=ValueError("header unavailable")),patch.object(raw.facts,"parse_sportsnavi_full_result",return_value=(frame,None)) as parse:
    raw.fetch_track_condition(race["raceId"],"2026-01-01",rec,race)
    fetch.assert_called_once()
    parse.assert_called_once()
    assert parse.call_args.args[0]=="same-page"
    assert all(r["track_condition"]=="良" for r in rec["rows"].values())
print("PASS source outcome statistics, bounded source ordering, archive scan revision, and single-response fallback")

# Race-specific JRA track evidence requires all 14 exact runner identities.
import raw_racing_data as _st
import copy
_names=["ディアスティマ","ユーキャンスマイル","マンオブスピリット","メロディーレーン","シークレットラン","ナムラカミカゼ","シルヴァーソニック","アドマイヤアルバ","ディバインフォース","ベスビアナイト","カウディーリョ","プリュムドール","アイアンバローズ","エドノフェリーチェ"]
_rid="202206050111";_day="2022-12-03"
_rec={"rows":{str(i):{"race_id":_rid,"date":_day,"horse_name":n,"surface":"芝","distance_m":"3600","track_condition":""} for i,n in enumerate(_names,1)}}
_race={"raceId":_rid,"horseNames":{str(i):n for i,n in enumerate(_names,1)}}
_bad=copy.deepcopy(_rec);_bad["rows"]["1"]["horse_name"]="別馬"
assert not _st.apply_verified_stayers_track(_bad,_rid,_day,_race)
assert _st.apply_verified_stayers_track(_rec,_rid,_day,_race)
assert all(row["track_condition"]=="良" for row in _rec["rows"].values())
assert not _st.apply_verified_stayers_track(_rec,_rid,_day,_race)
print("PASS official track evidence identity and idempotence")

# 2026 official report evidence must match the entire 15-runner roster.
_names26=["ゴールデンスナップ","シルブロン","ミラージュナイト","マイネルカンパーナ","メリオーレム","ヴェルミセル","メイショウブレゲ","チャックネイト","ローシャムパーク","ブレイヴロッカー","コーチェラバレー","パンジャ","ホーエリート","ショウナンラプンタ","コスモブッドレア"]
_rid26="202606050111";_day26="2026-12-05"
_rec26={"rows":{str(i):{"race_id":_rid26,"date":_day26,"horse_name":n,"surface":"芝","distance_m":"3600","track_condition":""} for i,n in enumerate(_names26,1)}}
_race26={"raceId":_rid26,"horseNames":{str(i):n for i,n in enumerate(_names26,1)}}
assert _st.apply_verified_stayers_track(_rec26,_rid26,_day26,_race26)
assert all(row["track_condition"]=="良" for row in _rec26["rows"].values())
assert not _st.apply_verified_stayers_track(_rec26,_rid26,_day26,_race26)
print("PASS 2026 official report track evidence")
