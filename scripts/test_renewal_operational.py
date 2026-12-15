"""The new operational entry point must fail closed at the R200 boundary."""
from renewal_operational import allowed,guard
assert not allowed({"round":201},{"pauseAfterRound":200,"renewalOperationalReady":True})
assert not allowed({"round":201},{"pauseAfterRound":None})
assert not allowed({"round":201},{"pauseAfterRound":None,"renewalOperationalReady":"true"})
assert not allowed({"round":200},{"pauseAfterRound":None,"renewalOperationalReady":True})
assert allowed({"round":201},{"pauseAfterRound":None,"renewalOperationalReady":True})
# Production may be running; test the guard without altering canonical files.
from unittest.mock import patch
with patch("renewal_operational.read_json",side_effect=[{"round":201},{"pauseAfterRound":200,"renewalOperationalReady":False}]):
    assert guard() is None
print("PASS explicit operational readiness and maintenance gates")
