"""One deterministic first-accepted rule shared by observation consumers."""


def first_accepted(versions):
    ordered=sorted(versions,key=lambda t:(t.get('task_created_at_ms') or 0,t.get('task_id') or ''))
    return next((t for t in ordered if t.get('submission_status')=='accepted'
        or t.get('first_submission_status')=='accepted'),ordered[0] if ordered else {})
