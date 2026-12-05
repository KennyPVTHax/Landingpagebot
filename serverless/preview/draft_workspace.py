"""Standalone local draft workspace. Does not serve or publish pages.
Sample analytics are synthetic counts for UI tests, not visitor tracking.
"""
import sqlite3
import time
from contextlib import closing
from pathlib import Path

MAX_DRAFTS = 2

class QuotaExceeded(Exception):
    pass

class DraftWorkspace:
    def __init__(self, database):
        self.database = Path(database)
        with closing(self.connect()) as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS demo_drafts (
                id INTEGER PRIMARY KEY,
                owner_id INTEGER NOT NULL CHECK(owner_id > 0),
                template TEXT NOT NULL CHECK(template IN ('01','02')),
                created_at INTEGER NOT NULL,
                deleted_at INTEGER,
                sample_views INTEGER NOT NULL DEFAULT 0 CHECK(sample_views >= 0),
                sample_downloads INTEGER NOT NULL DEFAULT 0 CHECK(sample_downloads >= 0)
            );
            CREATE INDEX IF NOT EXISTS demo_drafts_owner ON demo_drafts(owner_id, deleted_at);
            CREATE TRIGGER IF NOT EXISTS demo_draft_limit
            BEFORE INSERT ON demo_drafts
            WHEN NEW.deleted_at IS NULL AND (
                SELECT COUNT(*) FROM demo_drafts
                WHERE owner_id=NEW.owner_id AND deleted_at IS NULL
            ) >= 2
            BEGIN SELECT RAISE(ABORT, 'draft quota reached'); END;
            CREATE TRIGGER IF NOT EXISTS demo_no_restore
            BEFORE UPDATE OF deleted_at ON demo_drafts
            WHEN OLD.deleted_at IS NOT NULL AND NEW.deleted_at IS NOT OLD.deleted_at
            BEGIN SELECT RAISE(ABORT, 'archived draft is immutable'); END;
            """)
    def connect(self):
        db = sqlite3.connect(self.database, timeout=10)
        db.row_factory = sqlite3.Row
        return db
    def create(self, owner_id, template):
        if type(owner_id) is not int or owner_id <= 0 or template not in ("01","02"):
            raise ValueError("Invalid owner or template")
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            count = db.execute("SELECT COUNT(*) FROM demo_drafts WHERE owner_id=? AND deleted_at IS NULL", (owner_id,)).fetchone()[0]
            if count >= MAX_DRAFTS:
                raise QuotaExceeded("Delete an existing draft first")
            return db.execute("INSERT INTO demo_drafts(owner_id,template,created_at) VALUES (?,?,?)",
                              (owner_id,template,int(time.time()))).lastrowid
    def delete(self, owner_id, draft_id):
        with closing(self.connect()) as db, db:
            return db.execute("UPDATE demo_drafts SET deleted_at=? WHERE owner_id=? AND id=? AND deleted_at IS NULL",
                              (int(time.time()),owner_id,draft_id)).rowcount == 1
    def seed_sample_counts(self, owner_id, draft_id, *, views, downloads):
        # Fixture helper only; no public ingestion route.
        if any(type(n) is not int or not 0 <= n <= 10**9 for n in (views,downloads)):
            raise ValueError("Invalid sample counts")
        with closing(self.connect()) as db, db:
            result = db.execute("UPDATE demo_drafts SET sample_views=?,sample_downloads=? WHERE owner_id=? AND id=? AND deleted_at IS NULL",
                                (views,downloads,owner_id,draft_id))
            if result.rowcount != 1:
                raise LookupError("Active draft not found")
    def summary(self, owner_id):
        with closing(self.connect()) as db:
            rows = [dict(r) for r in db.execute(
                "SELECT id,template,created_at,deleted_at,sample_views,sample_downloads FROM demo_drafts WHERE owner_id=? ORDER BY id DESC",(owner_id,))]
        active = [r for r in rows if r["deleted_at"] is None]
        return {"mode":"synthetic-draft-workspace","active_count":len(active),
                "available_slots":MAX_DRAFTS-len(active),"lifetime_drafts":len(rows),
                "lifetime_sample_views":sum(r["sample_views"] for r in rows),
                "lifetime_sample_downloads":sum(r["sample_downloads"] for r in rows),
                "active_drafts":active,"archived_drafts":[r for r in rows if r["deleted_at"] is not None]}
