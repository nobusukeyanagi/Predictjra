"""Small deterministic research-only sample of actual betting selections."""
import hashlib
from functools import lru_cache

@lru_cache(maxsize=32768)
def sample_race(rid):
    return int.from_bytes(hashlib.sha256(str(rid).encode()).digest()[:2],"big")%64==0

def sample_pick(pred):
    payload=(tuple(pred["axes"]),tuple(sorted(pred["opponents"])))
    return hashlib.sha256(repr(payload).encode()).hexdigest()[:12]
