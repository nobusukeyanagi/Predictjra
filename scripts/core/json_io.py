"""Shared JSON persistence; preserve caller-specific wire formats.

Missing-file defaults are explicit. Malformed files are never treated as
missing. The temporary file is on the same filesystem as the destination.
"""
import json
import tempfile

_MISSING = object()


def read_json(path, default=_MISSING):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        if default is _MISSING:
            raise
        return default


def atomic_write_bytes(path, payload, *, max_bytes=None):
    if max_bytes is not None and len(payload) >= max_bytes:
        raise ValueError(f"File too large: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix="."+path.name+".",
                                         suffix=".tmp", delete=False) as handle:
            from pathlib import Path
            temp = Path(handle.name)
            handle.write(payload)
        temp.replace(path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def write_json(path, value, *, indent=None, sort_keys=False, max_bytes=None):
    options = {"ensure_ascii":False,"allow_nan":False,"sort_keys":sort_keys}
    if indent is None:
        options["separators"] = (",",":")
    else:
        options["indent"] = indent
    payload = (json.dumps(value, **options)+"\n").encode("utf-8")
    atomic_write_bytes(path, payload, max_bytes=max_bytes)
