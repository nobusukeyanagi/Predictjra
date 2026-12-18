"""R366 cutover and cyclic cultivation, using real R365 plus synthetic evidence."""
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
prior_boundary=read_envelope(store/"renewal_sessions/365/boundary.json.gz")
old_plan=read_envelope(store/"renewal_sessions/365/plan.json.gz")
assert validate_plan(old_plan)==old_plan and old_plan["layout"]["theoryCount"]==108
state=prior_boundary["ruleState"]
parents=prior_boundary["parents"]
prior=inputs(state,366)
cultivation,ranked=next_sources(366,parents,prior["previous"],prior_boundary)
assert list(cultivation)==list(CULTIVATION_ROLES)
assert [cultivation[r]["number"] for r in "ABC"]==[78,95,107]
assert cultivation["D"] is None and cultivation["E"] is None
bank=generate_bank(366,prior["parents"],prior["previous"],lambda a,b,stage:float(rule_id(a)!=rule_id(b)),ranked=ranked)
years=list(range(2020,2027))
event={"id":"fixture-incumbent"}
with patch("core.renewal_operational_v2.actual_bank",return_value=(bank,{})):
    plan=make_plan(366,parents,rule_state=state,source_commit="fixture",raw_commit="fixture",
                   years=years,runtime={},incumbent_event=event,root=root,cache=root/".ci-renewal-cache",
                   retired=prior_boundary["retired"],allocation_previous=prior_boundary)
assert validate_plan(plan)==plan
layout=plan["layout"]
assert layout["theoryCount"]==144 and layout["categoryCounts"]=={"maintain":36,"improve":36,"cultivate":60,"explore":12}
assert len(plan["tasks"])==12 and len(plan["parentRefs"])==3
assert [t["number"] for m in layout["models"] for t in m["theories"]]==list(range(1,145))
assert [m["role"] for m in layout["models"][6:11]]==list(CULTIVATION_ROLES)
assert [m["parentId"] for m in layout["models"][6:11]]==[cultivation[r]["id"] if cultivation[r] else None for r in CULTIVATION_ROLES]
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
assert report["candidateCount"]==144 and public["allocation"]=="3351-264"
assert len(candidate_slots(public))==144
assert boundary["ruleState"]["nextRound"]==367

# Construct complete 12-model synthetic boundaries to test the exact schedule,
# strict ties and vacancy logic independently of the parent metrics.
def simulation(round_no, *, explorer_score=90, promoted=(), missing=()):
    rows=[]
    for i,role in enumerate(ROLES):
        rows.append({"id":"m"+role,"modelId":"m"+role,"group":"maintain","role":role,"researchScore":100+i})
        rows.append({"id":"i"+role,"modelId":"i"+role,"group":"improve","role":role,"researchScore":50+i})
    extra=2
    for role in CULTIVATION_ROLES:
        group="explore" if role in missing else "cultivate"
        code=str(extra) if role in missing else role
        extra+=role in missing
        rows.append({"id":role,"modelId":role,"group":group,"role":code,"researchScore":70,"validationScore":999})
    rows.append({"id":"X","modelId":"X","group":"explore","role":"1","researchScore":explorer_score,"validationScore":0})
    by_id={e["id"]:e for e in rows}
    ids=list(promoted)+["m"+role for role in ROLES]
    selected={role:[by_id[key]] for role,key in zip(ROLES,ids)}
    # Add an inferior rule to prove comparison uses best score, not input order.
    rows.insert(0,{**by_id["X"],"id":"inferior","researchScore":1})
    return selected,{"round":round_no,"ranked":rows}

def choose(n,**kw):
    p,b=simulation(n,**kw)
    return {k:v["modelId"] for k,v in cultivation_sources(n+1,p,b).items()}

for n in range(366,381):
    slot=CULTIVATION_ROLES[(n-366)%5]
    assert choose(n)=={r:"X" if r==slot else r for r in CULTIVATION_ROLES}
    assert choose(n,explorer_score=70)==dict(zip(CULTIVATION_ROLES,CULTIVATION_ROLES))
    assert choose(n,explorer_score=69)==dict(zip(CULTIVATION_ROLES,CULTIVATION_ROLES))
assert choose(366,promoted=("B",),explorer_score=1)=={"A":"A","B":"X","C":"C","D":"D","E":"E"}
assert choose(366,promoted=("B","E"))=={"A":"A","B":"X","C":"C","D":"D"}
assert choose(366,promoted=("A","B","C"))=={"A":"X","D":"D","E":"E"}
assert choose(366,promoted=("A","X"))=={"B":"B","C":"C","D":"D","E":"E"}
assert choose(366,promoted=("X",))==dict(zip(CULTIVATION_ROLES,CULTIVATION_ROLES))
assert choose(367,missing=("B","E"))=={"A":"A","B":"X","C":"C","D":"D","E":"B"}
assert choose(367,missing=("A","D"),promoted=("X","C"))=={"A":"A","B":"B","C":"D","E":"E"}
# Temporary exploration uses the exact vacant slot's theory numbers.
from core.renewal_rule_round_v2 import build_layout
models=generate(367,parents,models_only=True,cultivation={"A":cultivation["A"],"C":cultivation["C"]})
gap=build_layout(367,models,bank,single=True)
assert [(m["group"],m["role"],m["theories"][0]["number"]) for m in gap["models"][6:]]==[
    ("cultivate","A",73),("explore","2",85),("cultivate","C",97),
    ("explore","3",109),("explore","4",121),("explore","1",133)]
assert gap["theoryCount"]==144 and gap["categoryCounts"]["explore"]==48
print("PASS real R365 -> R366 plan; 144-theory synthetic handoff, all-model selection, 5-slot rotation, ties and multiple promotions")
