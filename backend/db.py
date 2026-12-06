"""
db.py — SQLite schema + helpers (sync, using sqlite3)
"""
import sqlite3
import time
import secrets
import hashlib
from config import DB_PATH


def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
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
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        key_hash     TEXT UNIQUE NOT NULL,
        duration_days INTEGER NOT NULL,
        slot_quota   INTEGER NOT NULL DEFAULT 2,
        uses_left    INTEGER NOT NULL DEFAULT 1,
        expires_at   INTEGER NOT NULL
    );

    CREATE TABLE IF NOT EXISTS pages (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id      INTEGER NOT NULL REFERENCES users(id),
        subdomain    TEXT UNIQUE NOT NULL,
        title        TEXT DEFAULT '',
        apk_mode     TEXT NOT NULL DEFAULT 'github',  -- 'github' | 'url'
        apk_url      TEXT DEFAULT '',                  -- custom URL if mode=url
        gh_release_id TEXT DEFAULT '',                 -- GitHub release id if mode=github
        cf_account_idx INTEGER NOT NULL,
        gh_account_idx INTEGER NOT NULL,
        enabled      INTEGER DEFAULT 1,
        created_at   INTEGER DEFAULT (strftime('%s','now'))
    );

    CREATE TABLE IF NOT EXISTS audit (
        id        INTEGER PRIMARY KEY AUTOINCREMENT,
        actor_id  INTEGER,
        action    TEXT,
        detail    TEXT,
        ts        INTEGER DEFAULT (strftime('%s','now'))
    );
    """)
    conn.commit()
    conn.close()


# ── Users ──────────────────────────────────────────────────────────────────────

def get_or_create_user(telegram_id: int, name: str = "") -> dict:
    conn = get_conn()
    row = conn.execute("SELECT * FROM users WHERE telegram_id=?", (telegram_id,)).fetchone()
    if not row:
        conn.execute(
            "INSERT INTO users (telegram_id, name) VALUES (?,?)",
            (telegram_id, name)
        )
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
    expires = int(time.time()) + 60 * 60 * 24 * 365  # key itself valid 1 year
    conn = get_conn()
    conn.execute(
        "INSERT INTO access_keys (key_hash, duration_days, slot_quota, uses_left, expires_at) VALUES (?,?,?,?,?)",
        (h, duration_days, slot_quota, uses, expires)
    )
    conn.commit()
    conn.close()
    return raw


def redeem_key(raw_key: str, telegram_id: int, name: str = "") -> str | None:
    """Returns error string or None on success."""
    h = hashlib.sha256(raw_key.encode()).hexdigest()
    conn = get_conn()
    key = conn.execute(
        "SELECT * FROM access_keys WHERE key_hash=?", (h,)
    ).fetchone()
    if not key:
        conn.close()
        return "Invalid key."
    if key["uses_left"] <= 0:
        conn.close()
        return "Key already used up."
    if key["expires_at"] < int(time.time()):
        conn.close()
        return "Key expired."

    user = get_or_create_user(telegram_id, name)
    active_until = int(time.time()) + 60 * 60 * 24 * key["duration_days"]
    conn.execute(
        "UPDATE users SET active_until=?, slot_quota=?, suspended=0 WHERE telegram_id=?",
        (active_until, key["slot_quota"], telegram_id)
    )
    conn.execute(
        "UPDATE access_keys SET uses_left=uses_left-1 WHERE key_hash=?", (h,)
    )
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
    n = conn.execute(
        "SELECT COUNT(*) FROM pages WHERE user_id=? AND enabled=1", (user["id"],)
    ).fetchone()[0]
    conn.close()
    return n


def create_page(telegram_id: int, subdomain: str, title: str,
                apk_mode: str, apk_url: str,
                cf_idx: int, gh_idx: int) -> int:
    conn = get_conn()
    user = conn.execute("SELECT id FROM users WHERE telegram_id=?", (telegram_id,)).fetchone()
    cur = conn.execute(
        """INSERT INTO pages (user_id, subdomain, title, apk_mode, apk_url, cf_account_idx, gh_account_idx)
           VALUES (?,?,?,?,?,?,?)""",
        (user["id"], subdomain, title, apk_mode, apk_url, cf_idx, gh_idx)
    )
    conn.commit()
    page_id = cur.lastrowid
    conn.close()
    return page_id


def get_page_by_subdomain(subdomain: str) -> dict | None:
    conn = get_conn()
    row = conn.execute("SELECT * FROM pages WHERE subdomain=?", (subdomain,)).fetchone()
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


def update_page_apk(page_id: int, apk_mode: str, apk_url: str, gh_release_id: str = ""):
    conn = get_conn()
    conn.execute(
        "UPDATE pages SET apk_mode=?, apk_url=?, gh_release_id=? WHERE id=?",
        (apk_mode, apk_url, gh_release_id, page_id)
    )
    conn.commit()
    conn.close()


def disable_page(page_id: int):
    conn = get_conn()
    conn.execute("UPDATE pages SET enabled=0 WHERE id=?", (page_id,))
    conn.commit()
    conn.close()


def audit(actor_id: int, action: str, detail: str = ""):
    conn = get_conn()
    conn.execute(
        "INSERT INTO audit (actor_id, action, detail) VALUES (?,?,?)",
        (actor_id, action, detail)
    )
    conn.commit()
    conn.close()
