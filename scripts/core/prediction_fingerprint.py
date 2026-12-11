"""Streaming per-race prediction identity, independent of payoff totals."""
import hashlib
import json


class PredictionFingerprint:
    def __init__(self):
        self._hash = hashlib.sha256()
        self.count = 0

    def add(self, day, race_id, prediction):
        # Preserve main/second, opponent order, and excluded order. Ignore
        # model diagnostics not part of the published betting selection.
        payload = [str(day), str(race_id),
                   [int(n) for n in prediction.get("axes", [])],
                   [int(n) for n in prediction.get("opponents", [])],
                   [int(n) for n in prediction.get("excluded", [])]]
        encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self._hash.update(len(encoded).to_bytes(8, "big"))
        self._hash.update(encoded)
        self.count += 1

    def value(self):
        return {"version": 1, "races": self.count, "sha256": self._hash.hexdigest()}
