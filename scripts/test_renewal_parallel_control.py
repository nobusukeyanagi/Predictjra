"""Parallel replay envelope is accepted only for the exact frozen plan."""
from pathlib import Path
from copy import deepcopy
from importlib.util import spec_from_file_location,module_from_spec
from core.renewal_layout import fingerprint
root=Path(__file__).resolve().parents[1]
staged=root/".github/renewal-speedup/renewal_operational.py"
path=staged if staged.exists() else root/"scripts/renewal_operational.py"
spec=spec_from_file_location("parallel_control_fixture",path)
mod=module_from_spec(spec);spec.loader.exec_module(mod)
event={"id":"incumbent"}
plan={"identity":"p","runtime":{"code":"r"},"sourceCommit":"s","rawCommit":"raw","years":[2020]}
control={"sourceCommit":"s","rawCommit":"raw","record":{"id":"incumbent","yearly":{"2020":{"n":1}}},
         "coverage":{"2020":["race"]},"provenance":{"kind":"frozen-adopted-replay","eventDigest":fingerprint(event),"fingerprints":{"2020":{"races":1,"sha256":"a"*64}}}}
envelope={"planIdentity":"p","runtime":plan["runtime"],"control":control}
assert mod.check_control(plan,event,envelope)==control
for keys,val in [(("planIdentity",),"wrong"),(("runtime",),{}),(("control","sourceCommit"),"wrong"),(("control","rawCommit"),"wrong"),(("control","record","id"),"wrong"),(("control","provenance","eventDigest"),"wrong"),(("control","coverage","2020"),["race","race"]),(("control","provenance","fingerprints","2020","races"),2)]:
    bad=deepcopy(envelope);part=bad
    for k in keys[:-1]:part=part[k]
    part[keys[-1]]=val
    try:mod.check_control(plan,event,bad)
    except ValueError:pass
    else:raise AssertionError(keys)
print("PASS exact plan-bound parallel incumbent control")
