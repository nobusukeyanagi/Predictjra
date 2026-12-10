from integrated_research import add_candidates
from unittest.mock import patch
import continuous_lab as lab
plan={"specs":{},"sourceCommit":"frozen"}
with patch.object(lab,"prior_reports",return_value=[]):
    add_candidates(plan,{"round":109},"raw-frozen",lambda *args:{})
assert plan["rawCommit"]=="raw-frozen" and plan["researchMode"]=="integrated-v1"
assert len(plan["specs"])==48
assert {s["config"]["source"] for s in plan["specs"].values()}=={"recalculated","full"}
print("PASS unified round 109 candidate plan")
