"""Public candidate matrix checks across the model-count transition."""
from candidate_lineage import validate_candidate_matrix
from core.renewal_layout import CULTIVATION_START,model_count

def rejects(n,meta,candidates):
    try:
        validate_candidate_matrix(n,meta,candidates)
    except ValueError:
        return
    raise AssertionError("invalid candidate matrix accepted")

for n in (CULTIVATION_START-2,CULTIVATION_START-1,CULTIVATION_START,CULTIVATION_START+1):
    count=model_count(n)*12
    meta={str(i):(i,{}) for i in range(1,count+1)}
    candidates=[{"id":key} for key in meta]
    validate_candidate_matrix(n,meta,candidates)
    rejects(n,meta,candidates[:-1])
    rejects(n,meta,candidates+[candidates[0]])
    rejects(n,meta,candidates[:-1]+[candidates[0]])
    rejects(n,meta,candidates[:-1]+[{"id":"unknown"}])
    bad=dict(meta);bad[str(count)]=(1,{});rejects(n,bad,candidates)
    bad=dict(meta);bad[str(count)]=(count+1,{});rejects(n,bad,candidates)
print("PASS candidate matrix model-count boundary, duplicates and numbering")
