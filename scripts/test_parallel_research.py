"""Exercise immutable task partition, artifact merging and partial retry."""
from pathlib import Path
from tempfile import TemporaryDirectory
from copy import deepcopy
import continuous_lab as lab
from parallel_research import pending,model_groups,merge_result,plan_identity,expanded_identity

s={"round":251,"years":[2022,2023],"sourceCommit":"snapshot"}
p={"round":251,"sourceCommit":"snapshot","rawCommit":"raw",
   "specs":{"a":{"family":"index"},"b":{"family":"expanded","config":{"window":1}},
            "c":{"family":"expanded","config":{"window":1}},"d":{"family":"expanded","config":{"window":2}}},
   "researchManifest":{"version":2}}
groups=model_groups(p)
assert len(groups)==2 and list(groups.values())==[["b","c"],["d"]]
with TemporaryDirectory() as tmp:
    directory=Path(tmp)
    assert pending(s,p,directory)==list(groups)+["year-2022","year-2023"]
    def envelope(task,result):return {"task":task,"plan":plan_identity(s,p),"result":result}
    annual={"year":2022,"version":lab.VERSION,"sourceCommit":"snapshot",
            "totals":{"baseline":{"n":1},"a":{"n":1}},
            "predictionFingerprints":{"baseline":{"races":1},"a":{"races":1}}}
    merge_result(s,p,directory,envelope("year-2022",annual))
    assert pending(s,p,directory)==list(groups)+["year-2023"]
    try:merge_result(s,p,directory,{**envelope("year-2022",annual),"plan":"wrong"})
    except ValueError:pass
    else:raise AssertionError("Foreign snapshot accepted")
    conflict=deepcopy(annual);conflict["totals"]["a"]["other"]=9
    try:merge_result(s,p,directory,envelope("year-2022",conflict))
    except ValueError:pass
    else:raise AssertionError("Conflicting result accepted")
    assert lab.load(directory/"2022.json")==annual
    for task,keys in groups.items():
        result={"identity":expanded_identity(p),
          "records":{k:{str(y):{"raw_probability":{"n":1}} for y in s["years"]} for k in keys},
          "predictionFingerprints":{k:{str(y):{"races":1} for y in s["years"]} for k in keys}}
        merge_result(s,p,directory,envelope(task,result))
        assert task not in pending(s,p,directory)
    assert pending(s,p,directory)==["year-2023"]
    merge_result(s,p,directory,envelope("year-2023",{**annual,"year":2023}))
    assert not pending(s,p,directory)
    assert set(lab.load(directory/"expanded.json")["records"])=={"b","c","d"}
print("PASS parallel immutable tasks, disjoint model merge, partial retry and conflict rejection")
