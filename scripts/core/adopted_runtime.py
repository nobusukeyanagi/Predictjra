"""Use current source only if it is exactly the adopted source."""
def current(event):
    import promotion_gate as gate
    if not event.get("spec"):return True
    if event.get("codeDigest")!=gate.digest():return False
    try:gate.verify_runtime_manifest(event.get("runtimeManifest"))
    except RuntimeError:return False
    return True

def replay(root,event,days,*,raw_commit=None):
    if not current(event):
        from core.frozen_inference import replay as frozen
        return frozen(root,event,days,raw_commit=raw_commit)
    from threadpoolctl import threadpool_limits
    with threadpool_limits(limits=2):
        spec=event.get("spec") or {}
        if spec.get("family")=="renewal":
            from core.renewal_inference import replay
            from core.frozen_raw_days import reader
            raw=reader(root,raw_commit) if spec["model"]["structure"]["family"]=="expanded" else None
            return replay(spec["model"],spec["rule"],days,raw)
        if spec.get("family")=="expanded":
            from core.frozen_raw_days import reader
            from index_shadow import replay_projection
            return replay_projection(event["spec"],days,reader(root,raw_commit))
        from production_replay import replay as selection
        return selection(days,event)
