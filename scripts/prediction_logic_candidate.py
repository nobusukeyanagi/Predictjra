"""Stable entry point to the immutable shared JRA v68 baseline.

Candidate and production entry points intentionally remain separate. To try a
different baseline, create a new versioned module and change only the candidate
entry point; never edit an already-referenced version in place.
"""
from jra.baseline_v68 import *  # noqa: F401,F403
from jra import baseline_v68 as _baseline

def __getattr__(name):
    return getattr(_baseline, name)
