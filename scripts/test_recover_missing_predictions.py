from copy import deepcopy
from datetime import date
from recover_missing_predictions import target_card,needs_prediction
from recover_results import pending_days
from unittest.mock import patch
import recover_missing_predictions as recovery

rid="202606050401";day="2026-12-12"
race={"raceId":rid,"raceName":"未勝利","horseCount":5,"horseNames":{str(i):"H"+str(i) for i in range(1,6)},
      "prediction":None,"predictionDisabled":True,"predictionDisabledReason":"事前予想未公開","result":{"places":[[1],[2],[3]]}}
rows={str(i):{"race_id":rid,"date":day,"race_name":"2歳未勝利","surface":"芝","distance_m":"1600",
    "horse_number":str(i),"horse_name":"H"+str(i),"horse_id":"id"+str(i),"sex_age":"牡2",
    "weight_carried":"55","jockey":"J","trainer":"T","waku":str(i),
    "finish_position":str(i),"win_odds":"2","popularity":str(i),"horse_weight":"500","time":"1:34.5"} for i in range(1,6)}
record={"rows":rows,"sources":["fixture"]}
hist={"id1":[{"date":"2026-11-01"}]}
card=target_card(race,day,record,hist)
assert card["entries"][0]["histories"]==hist["id1"]
assert not {"finish_position","win_odds","popularity","horse_weight","time"} & set(card["entries"][0])
other=deepcopy(record)
for r in other["rows"].values():r.update(finish_position="5",win_odds="999",popularity="5",horse_weight="999",time="9:59.9")
assert target_card(race,day,other,hist)==card
for bad in ({"id1":[{"date":day}]},{"id1":[{"date":"2026-12-13"}]}):
    try:target_card(race,day,record,bad)
    except ValueError:pass
    else:raise AssertionError("future history accepted")
other=deepcopy(record);other["rows"].pop("5")
try:target_card(race,day,other,hist)
except ValueError:pass
else:raise AssertionError("incomplete roster accepted")
assert needs_prediction(race) and not needs_prediction({**race,"raceName":"新馬"}) and not needs_prediction({**race,"prediction":{"axes":[1,2]}})
assert pending_days({"days":[{"date":day,"races":[race]}]},date(2026,12,14),{},predictions=True)==[day]
with patch.object(recovery,"verify_calibration",side_effect=ValueError("future calibration")):
    diagnostics={}
    with patch.object(recovery.raw,"read_day",return_value={}):
        assert recovery.recover_day({},{"date":day,"races":[race]},diagnostics)==0
    assert diagnostics["predictionRecoveryErrors"] and race["prediction"] is None
print("PASS missing-prediction recovery, complete roster, no target outcome features, strict date and retries")
