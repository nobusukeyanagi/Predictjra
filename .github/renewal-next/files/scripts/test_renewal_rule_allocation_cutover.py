"""R376 rule allocation cutover, using real R375 plus synthetic worker evidence."""
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch
from core.renewal_layout import ROLES, CULTIVATION_ROLES, fingerprint
from core.renewal_envelope import read_envelope
from core.renewal_generation import model_id, generate
from core.renewal_allocation import next_sources
from core.renewal_cultivation import cultivation_sources
from core.renewal_rule_policy import generate_bank, rule_id
from core.renewal_rule_state_v2 import inputs
from core.renewal_operational_v2 import make_plan, validate_plan, with_replay
from core.renewal_rule_boundary_v2 import finalize
from core.renewal_report import prepare_records
from core.renewal_rule_public_v2 import candidate_slots

root=Path(__file__).resolve().parents[1]
store=root/"data/history_cache/continuous_lab"
prior_boundary=read_envelope(store/"renewal_sessions/375/boundary.json.gz")
old_plan=read_envelope(store/"renewal_sessions/375/plan.json.gz")
assert validate_plan(old_plan)==old_plan and old_plan["layout"]["theoryCount"]==144
state=prior_boundary["ruleState"]
parents=prior_boundary["parents"]
prior=inputs(state,376)
cultivation,ranked=next_sources(376,parents,prior["previous"],prior_boundary)
assert set(cultivation)<=set(CULTIVATION_ROLES)
bank=generate_bank(376,prior["parents"],prior["previous"],lambda a,b,stage:float(rule_id(a)!=rule_id(b)),ranked=ranked)
assert len(ranked)==5
assert [(r["group"],r["role"]) for r in bank]==[(g,str(i+1)) for g,count in (("maintain",1),("improve",5),("explore",6)) for i in range(count)]
assert bank[0]["id"]==rule_id(ranked[0])
assert [r["parentRuleId"] for r in bank[1:6]]==list(map(rule_id,ranked))
assert not set(map(rule_id,prior["previous"])).intersection(r["id"] for r in bank[1:])
years=list(range(2020,2027))
event={"id":"fixture-incumbent"}
with patch("core.renewal_operational_v2.actual_bank",return_value=(bank,{})):
    plan=make_plan(376,parents,rule_state=state,source_commit="fixture",raw_commit="fixture",
                   years=years,runtime={},incumbent_event=event,root=root,cache=root/".ci-renewal-cache",
                   retired=prior_boundary["retired"],allocation_previous=prior_boundary)
assert validate_plan(plan)==plan
layout=plan["layout"]
assert layout["theoryCount"]==144 and sum(layout["categoryCounts"].values())==144
assert len(plan["tasks"])==12 and len(plan["parentRefs"])==3
assert [t["number"] for m in layout["models"] for t in m["theories"]]==list(range(1,145))
assert len({m["modelIdentity"] for m in layout["models"]})==12

# Exercise real validation, all-model rule ranking, boundary selection, exact
# cardinality and public handoff using deterministic fictional annual records.
coverage={str(y):[str(y)+"-fixture"] for y in years}
def record(tid,score,rule_no=0):
    picks=[1,2,3+rule_no]
    yrow={"n":1,"win":score,"tri":score,"winStake":100,"triStake":100,
          "winHits":1,"triHits":1,"winCapped":score,"triCapped":score}
    return {"id":tid,"snapshot":"fixture","coverage":coverage,"yearly":{str(y):deepcopy(yrow) for y in years},
            "predictions":{str(y):[picks] for y in years}}
workers={}
for i,(mid,task) in enumerate(plan["tasks"].items()):
    # The explorer is best and must be eligible for inheritance.
    rows={t["id"]:record(t["id"],60+i*2+j,j) for j,t in enumerate(task["theories"])}
    workers[mid]={"modelId":mid,"sourceCommit":"fixture","rawCommit":"fixture","runtime":{},
                  "snapshot":"fixture","coverage":coverage,"records":rows}
incumbent=record(event["id"],100)
fps={str(y):{"races":1,"sha256":"a"*64} for y in years}
control={"sourceCommit":"fixture","rawCommit":"fixture","coverage":coverage,"record":incumbent,
         "provenance":{"eventDigest":fingerprint(event),"kind":"frozen-adopted-replay","fingerprints":fps}}
boundary=finalize(plan,workers,control)
boundary["planIdentity"]=plan["identity"]
assert boundary["candidateCount"]==144 and boundary["candidateModelCount"]==12
assert boundary["parents"]["score"][0]["group"]=="explore"
assert len(boundary["ranked"])==144
proof={"id":boundary["selected"]["id"],"yearly":boundary["selected"]["yearly"],"exactPicksVerified":len(years),
       "predictionFingerprints":fps}
boundary=with_replay(plan,boundary,proof)
proof={**proof,"modelId":boundary["selected"]["modelId"],"planIdentity":plan["identity"],
       "boundaryDigest":fingerprint(boundary),"productionPromoted":False}
public,report=prepare_records(plan,boundary,incumbent,incumbent["yearly"],proof)
assert report["candidateCount"]==144 and public["allocation"]=="3351-156"
assert len(candidate_slots(public))==144
assert boundary["ruleState"]["nextRound"]==377


assert len(boundary["parentRules"]["rankedRuleIds"])==5
from core.renewal_allocation import next_sources
next_prior=inputs(boundary["ruleState"],377)
assert len(next_sources(377,boundary["parents"],next_prior["previous"],boundary)[1])==5
print("PASS R376 rule cutover, 144 theories, verified boundary and public slots; R377 sources")
