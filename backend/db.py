"""
db.py — SQLite schema + helpers
"""
import sqlite3
import time
import secrets
import hashlib
from config import DB_PATH


def get_conn():
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=15000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db():
    conn = get_conn()
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS users (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        telegram_id     INTEGER UNIQUE NOT NULL,
        name            TEXT DEFAULT '',
        active_until    INTEGER DEFAULT 0,
        slot_quota      INTEGER DEFAULT 2,
        suspended       INTEGER DEFAULT 0,
        cf_account_idx  INTEGER DEFAULT NULL,
        gh_account_idx  INTEGER DEFAULT NULL,
        created_at      INTEGER DEFAULT (strftime('%s','now'))
    );

    CREATE TABLE IF NOT EXISTS access_keys (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        key_hash      TEXT UNIQUE NOT NULL,
        duration_days INTEGER NOT NULL,
        slot_quota    INTEGER NOT NULL DEFAULT 2,
        uses_left     INTEGER NOT NULL DEFAULT 1,
        expires_at    INTEGER NOT NULL
    );

    CREATE TABLE IF NOT EXISTS pages (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id         INTEGER NOT NULL REFERENCES users(id),
        subdomain       TEXT UNIQUE NOT NULL,
        project_name    TEXT DEFAULT '',
        title           TEXT DEFAULT '',
        apk_mode        TEXT NOT NULL DEFAULT 'github',
        apk_url         TEXT DEFAULT '',
        gh_release_id   TEXT DEFAULT '',
        template        TEXT NOT NULL DEFAULT 'playstore',
        cf_account_idx  INTEGER NOT NULL,
        gh_account_idx  INTEGER NOT NULL,
        enabled         INTEGER DEFAULT 1,
        created_at      INTEGER DEFAULT (strftime('%s','now'))
    );

    CREATE TABLE IF NOT EXISTS page_events (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        page_id    INTEGER NOT NULL REFERENCES pages(id),
        event      TEXT NOT NULL CHECK(event IN ('view','download')),
        created_at INTEGER DEFAULT (strftime('%s','now'))
    );

    CREATE TABLE IF NOT EXISTS audit (
        id        INTEGER PRIMARY KEY AUTOINCREMENT,
        actor_id  INTEGER,
        action    TEXT,
        detail    TEXT,
        ts        INTEGER DEFAULT (strftime('%s','now'))
    );

    CREATE TABLE IF NOT EXISTS config (
        key   TEXT PRIMARY KEY,
        value TEXT NOT NULL,
        updated_at INTEGER DEFAULT (strftime('%s','now'))
    );
    """)
    conn.execute("BEGIN IMMEDIATE")
    if not any(row["name"] == "template" for row in conn.execute("PRAGMA table_info(pages)")):
        conn.execute("ALTER TABLE pages ADD COLUMN template TEXT NOT NULL DEFAULT 'playstore'")
    conn.commit()
    conn.close()


# ── Users ──────────────────────────────────────────────────────────────────────

def get_or_create_user(telegram_id: int, name: str = "") -> dict:
    conn = get_conn()
    row = conn.execute("SELECT * FROM users WHERE telegram_id=?", (telegram_id,)).fetchone()
    if not row:
        conn.execute("INSERT INTO users (telegram_id, name) VALUES (?,?)", (telegram_id, name))
        conn.commit()
        row = conn.execute("SELECT * FROM users WHERE telegram_id=?", (telegram_id,)).fetchone()
    conn.close()
    return dict(row)


def get_user(telegram_id: int) -> dict | None:
    conn = get_conn()
    row = conn.execute("SELECT * FROM users WHERE telegram_id=?", (telegram_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def set_user_accounts(telegram_id: int, cf_idx: int, gh_idx: int):
    conn = get_conn()
    conn.execute(
        "UPDATE users SET cf_account_idx=?, gh_account_idx=? WHERE telegram_id=?",
        (cf_idx, gh_idx, telegram_id)
    )
    conn.commit()
    conn.close()


def is_user_active(user: dict) -> bool:
    return (not user["suspended"]) and (user["active_until"] > int(time.time()))


# ── Access keys ───────────────────────────────────────────────────────────────

def create_access_key(duration_days: int, slot_quota: int, uses: int) -> str:
    raw = secrets.token_urlsafe(20)
    h = hashlib.sha256(raw.encode()).hexdigest()
    expires = int(time.time()) + 60 * 60 * 24 * 365
    conn = get_conn()
    conn.execute(
        "INSERT INTO access_keys (key_hash, duration_days, slot_quota, uses_left, expires_at) VALUES (?,?,?,?,?)",
        (h, duration_days, slot_quota, uses, expires)
    )
    conn.commit()
    conn.close()
    return raw


def redeem_key(raw_key: str, telegram_id: int, name: str = "") -> str | None:
    h = hashlib.sha256(raw_key.encode()).hexdigest()
    conn = get_conn()
    key = conn.execute("SELECT * FROM access_keys WHERE key_hash=?", (h,)).fetchone()
    if not key:
        conn.close()
        return "Invalid key."
    if key["uses_left"] <= 0:
        conn.close()
        return "Key already used up."
    if key["expires_at"] < int(time.time()):
        conn.close()
        return "Key expired."
    get_or_create_user(telegram_id, name)
    active_until = int(time.time()) + 60 * 60 * 24 * key["duration_days"]
    conn.execute(
        "UPDATE users SET active_until=?, slot_quota=?, suspended=0 WHERE telegram_id=?",
        (active_until, key["slot_quota"], telegram_id)
    )
    conn.execute("UPDATE access_keys SET uses_left=uses_left-1 WHERE key_hash=?", (h,))
    conn.commit()
    conn.close()
    return None


# ── Pages ─────────────────────────────────────────────────────────────────────

def count_user_pages(telegram_id: int) -> int:
    conn = get_conn()
    user = conn.execute("SELECT id FROM users WHERE telegram_id=?", (telegram_id,)).fetchone()
    if not user:
        conn.close()
        return 0
    n = conn.execute("SELECT COUNT(*) FROM pages WHERE user_id=? AND enabled=1", (user["id"],)).fetchone()[0]
    conn.close()
    return n


def create_page(telegram_id: int, subdomain: str, project_name: str,
                title: str, apk_mode: str, apk_url: str,
                cf_idx: int, gh_idx: int, template: str = "playstore") -> int:
    conn = get_conn()
    user = conn.execute("SELECT id FROM users WHERE telegram_id=?", (telegram_id,)).fetchone()
    cur = conn.execute(
        """INSERT INTO pages (user_id, subdomain, project_name, title, apk_mode, apk_url, cf_account_idx, gh_account_idx, template)
           VALUES (?,?,?,?,?,?,?,?,?)""",
        (user["id"], subdomain, project_name, title, apk_mode, apk_url, cf_idx, gh_idx, template)
    )
    conn.commit()
    page_id = cur.lastrowid
    conn.close()
    return page_id


def update_page_subdomain(page_id: int, subdomain: str, project_name: str):
    conn = get_conn()
    conn.execute(
        "UPDATE pages SET subdomain=?, project_name=? WHERE id=?",
        (subdomain, project_name, page_id)
    )
    conn.commit()
    conn.close()


def get_page_by_id(page_id: int) -> dict | None:
    conn = get_conn()
    row = conn.execute("SELECT * FROM pages WHERE id=?", (page_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def get_user_pages(telegram_id: int) -> list[dict]:
    conn = get_conn()
    user = conn.execute("SELECT id FROM users WHERE telegram_id=?", (telegram_id,)).fetchone()
    if not user:
        conn.close()
        return []
    rows = conn.execute(
        "SELECT * FROM pages WHERE user_id=? ORDER BY created_at DESC", (user["id"],)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def disable_page(page_id: int):
    conn = get_conn()
    conn.execute("UPDATE pages SET enabled=0 WHERE id=?", (page_id,))
    conn.commit()
    conn.close()


# ── Analytics ─────────────────────────────────────────────────────────────────

def record_event(page_id: int, event: str):
    """event = 'view' | 'download'"""
    conn = get_conn()
    conn.execute("INSERT INTO page_events (page_id, event) VALUES (?,?)", (page_id, event))
    conn.commit()
    conn.close()


def get_page_stats(page_id: int) -> dict:
    conn = get_conn()
    views = conn.execute(
        "SELECT COUNT(*) FROM page_events WHERE page_id=? AND event='view'", (page_id,)
    ).fetchone()[0]
    downloads = conn.execute(
        "SELECT COUNT(*) FROM page_events WHERE page_id=? AND event='download'", (page_id,)
    ).fetchone()[0]
    conn.close()
    return {"views": views, "downloads": downloads}


def get_user_lifetime_stats(telegram_id: int) -> dict:
    """Total views + downloads across ALL pages ever (including deleted)."""
    conn = get_conn()
    user = conn.execute("SELECT id FROM users WHERE telegram_id=?", (telegram_id,)).fetchone()
    if not user:
        conn.close()
        return {"pages_created": 0, "total_views": 0, "total_downloads": 0}
    pages_created = conn.execute(
        "SELECT COUNT(*) FROM pages WHERE user_id=?", (user["id"],)
    ).fetchone()[0]
    stats = conn.execute(
        """SELECT
            COALESCE(SUM(CASE WHEN pe.event='view' THEN 1 ELSE 0 END),0) AS views,
            COALESCE(SUM(CASE WHEN pe.event='download' THEN 1 ELSE 0 END),0) AS downloads
           FROM pages p
           LEFT JOIN page_events pe ON pe.page_id=p.id
           WHERE p.user_id=?""",
        (user["id"],)
    ).fetchone()
    conn.close()
    return {
        "pages_created": pages_created,
        "total_views": stats[0],
        "total_downloads": stats[1],
    }


def get_platform_stats() -> dict:
    """Owner-only: total platform stats."""
    conn = get_conn()
    total_pages = conn.execute("SELECT COUNT(*) FROM pages WHERE enabled=1").fetchone()[0]
    total_views = conn.execute("SELECT COUNT(*) FROM page_events WHERE event='view'").fetchone()[0]
    total_downloads = conn.execute("SELECT COUNT(*) FROM page_events WHERE event='download'").fetchone()[0]
    total_users = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    active_users = conn.execute(
        "SELECT COUNT(*) FROM users WHERE suspended=0 AND active_until>?", (int(time.time()),)
    ).fetchone()[0]
    suspended_users = conn.execute("SELECT COUNT(*) FROM users WHERE suspended=1").fetchone()[0]
    audit_entries = conn.execute("SELECT COUNT(*) FROM audit").fetchone()[0]
    conn.close()
    return {
        "accounts": total_users,
        "active_accounts": active_users,
        "suspended_accounts": suspended_users,
        "audit_entries": audit_entries,
        "total_pages": total_pages,
        "total_views": total_views,
        "total_downloads": total_downloads,
    }


def get_all_users_paginated(offset: int, limit: int = 25) -> tuple[list, bool]:
    conn = get_conn()
    rows = conn.execute(
        "SELECT telegram_id, active_until, suspended FROM users ORDER BY id LIMIT ? OFFSET ?",
        (limit + 1, offset)
    ).fetchall()
    has_more = len(rows) > limit
    now = int(time.time())
    result = []
    for r in rows[:limit]:
        d = dict(r)
        if d["suspended"]:
            d["status"] = "suspended"
        elif d["active_until"] > now:
            d["status"] = "active"
        else:
            d["status"] = "expired"
        d["expires_at"] = d["active_until"]
        result.append(d)
    conn.close()
    return result, has_more


def get_all_keys_paginated(offset: int, limit: int = 25) -> tuple[list, bool]:
    conn = get_conn()
    rows = conn.execute(
        "SELECT id, uses_left, expires_at FROM access_keys ORDER BY id LIMIT ? OFFSET ?",
        (limit + 1, offset)
    ).fetchall()
    has_more = len(rows) > limit
    now = int(time.time())
    result = []
    for r in rows[:limit]:
        d = dict(r)
        if d["expires_at"] < now:
            d["status"] = "expired"
        elif d["uses_left"] <= 0:
            d["status"] = "used"
        else:
            d["status"] = "available"
        d["remaining"] = d["uses_left"]
        result.append(d)
    conn.close()
    return result, has_more


def audit(actor_id: int, action: str, detail: str = ""):
    conn = get_conn()
    conn.execute(
        "INSERT INTO audit (actor_id, action, detail) VALUES (?,?,?)",
        (actor_id, action, detail)
    )
    conn.commit()
    conn.close()


# ── Config store ──────────────────────────────────────────────────────────────

def set_config(key: str, value: str):
    conn = get_conn()
    conn.execute(
        "INSERT INTO config (key, value, updated_at) VALUES (?,?,strftime('%s','now')) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
        (key, value)
    )
    conn.commit()
    conn.close()


def get_config(key: str) -> str | None:
    conn = get_conn()
    row = conn.execute("SELECT value FROM config WHERE key=?", (key,)).fetchone()
    conn.close()
    return row["value"] if row else None
