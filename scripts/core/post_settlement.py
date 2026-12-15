"""Exact post-settlement disqualifications verified during historical acquisition."""
POST_SETTLEMENT_DISQUALIFICATIONS = {
    "202005050104": {"date":"2020-11-07","horse":"ソーヴァリアント","top":(5,6,10),"settled":(3,5,6),"win":170,"tri":2720,"roster":10,
                      "source":"https://app.jra.jp/JRADB/accessS.html?CNAME=sw01sde1005202005010420201107%2F00"},
    "201406040206": {"date":"2014-12-07","horse":"ピンクブーケ","top":(6,13,10),"settled":(3,6,13),"win":3620,"tri":242340,"roster":13,
                      "source":"https://app.jra.jp/JRADB/accessS.html?CNAME=sw01sde1006201404020620141207%2F0A"},
}

def verified_settled_result(race_id, result):
    e=POST_SETTLEMENT_DISQUALIFICATIONS.get(race_id)
    return bool(e and result.get("places")==[[n] for n in e["top"]]
        and result.get("settledPlaces")==[[n] for n in e["settled"]]
        and result.get("winPayouts")==[{"horses":[e["settled"][0]],"payout":e["win"]}]
        and result.get("trifectas")==[{"horses":list(e["settled"]),"payout":e["tri"]}])

def settlement_places(result):
    if "settledPlaces" not in result:
        return result["places"]
    if not any(verified_settled_result(rid,result) for rid in POST_SETTLEMENT_DISQUALIFICATIONS):
        raise ValueError("unverified post-settlement result")
    return result["settledPlaces"]
