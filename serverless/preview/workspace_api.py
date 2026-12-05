"""Local owner dashboard data adapter. No publishing or account mutations."""
import sqlite3
import time
from pathlib import Path
from contextlib import closing
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from identity import verify_identity

class IdentityRequest(BaseModel):
    init_data: str = Field(min_length=1, max_length=16384)

def read_summary(path: Path, *, now: int | None = None) -> dict:
    clock = int(time.time()) if now is None else now
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=3)) as conn:
        conn.execute("PRAGMA query_only=ON")
        conn.execute("BEGIN")
        total, active, suspended = conn.execute(
            "SELECT COUNT(*), COALESCE(SUM(CASE WHEN suspended=0 AND active_until>? THEN 1 ELSE 0 END),0), COALESCE(SUM(CASE WHEN suspended=1 THEN 1 ELSE 0 END),0) FROM users",
            (clock,),
        ).fetchone()
        audit_count = conn.execute("SELECT COUNT(*) FROM audit").fetchone()[0]
        conn.rollback()
    return {"accounts": total, "active_accounts": active, "suspended_accounts": suspended, "audit_entries": audit_count}

def make_workspace_app(bot_token: str, owner_ids: frozenset[int], database: Path) -> FastAPI:
    if not bot_token or not owner_ids:
        raise ValueError("Authentication configuration required")
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/health")
    def health():
        return {"ok": True, "mode": "local-read-only"}

    @app.post("/summary")
    def summary(request: IdentityRequest):
        try:
            uid = verify_identity(request.init_data, bot_token)
        except ValueError:
            raise HTTPException(401, "Invalid or expired identity") from None
        if uid not in owner_ids:
            raise HTTPException(403, "Owner access required")
        try:
            return read_summary(database)
        except sqlite3.Error:
            raise HTTPException(503, "Database unavailable") from None

    return app
