"""Bounded exact per-rule originality cache; snapshot includes runtime and data."""
from .renewal_layout import fingerprint
import math

LIMIT=4096

class PairCache:
    def __init__(self,snapshot,saved=None):
        self.snapshot=snapshot;self.hits=0
        if saved and saved.get("snapshot")==snapshot:
            values=saved.get("values",{})
            self.values={k:v for k,v in values.items() if isinstance(k,str) and len(k)==64 and type(v) in (int,float) and math.isfinite(v) and 0<=v<=1}
        else:self.values={}
    def value(self,a,b,rule,calculate):
        key=fingerprint([*sorted((a,b)),rule])
        if key in self.values:
            self.hits+=1
            val=self.values.pop(key)
        else:
            val=calculate()
            if not math.isfinite(val) or not 0<=val<=1:raise ValueError("invalid pair distance")
        self.values[key]=val
        while len(self.values)>LIMIT:self.values.pop(next(iter(self.values)))
        return val
    def export(self):
        return {"snapshot":self.snapshot,"values":dict(self.values)}
