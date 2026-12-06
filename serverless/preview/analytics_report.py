"""Read-only reporting for the synthetic local draft workspace.

Personal reporting contains only that synthetic user's totals.
Owner-wide reporting contains aggregate totals, with no user or page identifiers.
No real visitor tracking, notification sending, publishing, or external API access.
"""
from contextlib import closing
from pathlib import Path
import sqlite3

def _totals(db, owner_id=None):
    where = "" if owner_id is None else " WHERE owner_id=?"
    args = () if owner_id is None else (owner_id,)
    row = db.execute(
        "SELECT COUNT(*), "
        "COALESCE(SUM(CASE WHEN deleted_at IS NULL THEN 1 ELSE 0 END),0), "
        "COALESCE(SUM(sample_views),0), COALESCE(SUM(sample_downloads),0) "
        "FROM demo_drafts" + where, args
    ).fetchone()
    return dict(zip(("lifetime_drafts","active_drafts","sample_views","sample_downloads"), row))

def report(database, actor_id, owners):
    if type(actor_id) is not int or actor_id <= 0:
        raise ValueError("Invalid synthetic account")
    path = Path(database).resolve(strict=True)
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True, timeout=5)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        result = {"mode":"synthetic-local-report", "personal":_totals(db,actor_id)}
        if actor_id in owners:
            result["overall"] = _totals(db)
        return result
