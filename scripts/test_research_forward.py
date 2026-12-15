"""No validation leakage or retrospective enrollment in prospective cohort."""
from copy import deepcopy
from research_forward import choose,eligible_days,summary
from core.policy import RESEARCH_CATEGORIES
def row(score):
    return {"winStake":100,"triStake":100,"win":score,"tri":score}
report={"generationDiagnostics":{"policy":"generalization-v1"},"ranked":[
    {"id":cat+str(i),"category":cat,"spec":{"family":"index"},"development":row(90-i),
     "check":row(999*i)} for cat in RESEARCH_CATEGORIES for i in range(2)]}
selected=choose(report)
assert [x["id"] for x in selected]==[cat+"0" for cat in RESEARCH_CATEGORIES]
other=deepcopy(report)
for r in other["ranked"]:r["check"]=row(1000-r["check"]["win"])
assert choose(other)==selected
assert choose({**report,"generationDiagnostics":{}}) is None
days=[{"date":d,"races":[{"raceId":d,"prediction":{"axes":[1,2],"opponents":[3]}}]} for d in ("2026-12-10","2026-12-11","2026-12-12","2026-12-13")]
days.append({"date":"2026-12-14","races":[{"raceId":"x","prediction":{},"result":{ "places":[[1],[2],[3]]}}]})
cohort={"dates":{"2026-12-12":{}},"candidates":selected}
assert [d["date"] for d in eligible_days(days,cohort,"2026-12-11")]==["2026-12-13"]
assert summary(cohort)["races"]==0
print("PASS frozen research-only prospective enrollment, date boundary and no retrospective score")

from core.renewal_layout import GROUPS
new={"researchMode":"renewal-report-v1","ranked":[{"id":cat,"category":cat,"spec":{"family":"renewal"},"development":row(90)} for cat in GROUPS]}
assert [x["category"] for x in choose(new)]==list(GROUPS)
