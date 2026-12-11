#!/usr/bin/env python3
"""Only publish when the public dashboard has a substantive change.

A missing/unreachable public snapshot always requests publication, so a failed
dispatch or deployment cannot permanently suppress a later retry.
"""
import copy
import json
import sys
from urllib.request import urlopen
from core.http_io import fetch_public_json
from build_lab_dashboard import build

PUBLIC = "https://nobusukeyanagi.github.io/Predictjra/data/logic-lab.json"


def meaningful(data):
    value = copy.deepcopy(data)
    value.pop("publishedAt", None)
    value.pop("checkpointAt", None)
    coverage = (value.get("rawRacing") or {}).get("coverage")
    if isinstance(coverage, dict):
        # These change on a retry even if no new facts were acquired.
        coverage.pop("updatedAt", None)
        coverage.pop("retry", None)
        coverage.pop("inputRevision", None)
        coverage.pop("archiveScanRevision", None)
        coverage.pop("archiveScanVersion", None)
    return value


def changed(local, public):
    return meaningful(local) != meaningful(public)


def needs_publication():
    try:
        local = build()
        public = fetch_public_json(PUBLIC,timeout=20,opener=urlopen)
        return changed(local, public)
    except Exception as exc:
        print("Publication comparison unavailable; publish to recover:", exc, file=sys.stderr)
        return True


if __name__ == "__main__":
    print("true" if needs_publication() else "false")
