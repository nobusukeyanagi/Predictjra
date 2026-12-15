"""Checksummed renewal artifacts; standard-library only."""
import gzip,json
from .renewal_layout import fingerprint
from .json_io import atomic_write_bytes

def write_envelope(path,payload):
    data=json.dumps({"digest":fingerprint(payload),"payload":payload},separators=(",",":"),allow_nan=False).encode()
    atomic_write_bytes(path,gzip.compress(data,compresslevel=3,mtime=0))

def read_envelope(path):
    with gzip.open(path,"rb") as f:raw=f.read(256*1024*1024+1)
    if len(raw)>256*1024*1024:raise ValueError("oversized checkpoint")
    w=json.loads(raw)
    if w["digest"]!=fingerprint(w["payload"]):raise ValueError("checkpoint checksum mismatch")
    return w["payload"]

