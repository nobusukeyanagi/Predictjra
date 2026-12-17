# Phase 4: installed dependency cache

Restore exact runner/Python/requirements-scoped isolated virtual environments in four compute jobs. Validate Python identity, imports, pinned versions and pip check; rebuild on a miss. Keep pip fallback and full Git history for frozen replay. Numerical runtime and research sources are unchanged. Measure real warm restore time versus previous installation, and preserve independent candidate replay. Activated only at an unfrozen round boundary.
