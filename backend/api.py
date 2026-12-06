"""
api.py — aiohttp web server
Handles Mini App API + internal download notification endpoint.
"""
import json
import random
import time
import hashlib
import hmac
import logging
from aiohttp import web

import db
from config import (
    CF_ACCOUNTS, GH_ACCOUNTS, INTERNAL_TOKEN,
    API_PORT, MINI_APP_SECRET, WEBHOOK_HOST
)
from cf import cf_deploy_page, cf_delete_page, cf_d1_insert
from gh import gh_get_latest_release_url

log = logging.getLogger(__name__)

# ── Helpers ────────────────────────────────────────────────────────────────────

def _json(data, status=200):
    return web.Response(
        text=json.dumps(data, ensure_ascii=False),
        content_type="application/json",
        status=status,
    )


def _err(msg: str, status=400):
    return _json({"ok": False, "error": msg}, status)


def _ok(data: dict = None):
    return _json({"ok": True, **(data or {})})


def verify_telegram_init_data(init_data: str, bot_token: str) -> dict | None:
    """Validate Telegram WebApp initData. Returns parsed fields or None."""
    try:
        pairs = {}
        hash_val = ""
        for part in init_data.split("&"):
            k, _, v = part.partition("=")
            if k == "hash":
                hash_val = v
            else:
                pairs[k] = v

        data_check = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
        secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
        expected = hmac.new(secret, data_check.encode(), hashlib.sha256).hexdigest()

        if not hmac.compare_digest(expected, hash_val):
            return None

        user_json = pairs.get("user", "{}")
        return json.loads(user_json)
    except Exception:
        return None


def _get_user_from_request(request: web.Request) -> dict | None:
    """
    Pull Telegram user from Authorization header.
    Header: Authorization: tma <initData>
    """
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("tma "):
        return None
    init_data = auth[4:]
    from config import BOT_TOKEN
    return verify_telegram_init_data(init_data, BOT_TOKEN)


def _assign_accounts(telegram_id: int) -> tuple[int, int]:
    """Deterministically but randomly assign CF and GH account indexes."""
    seed = telegram_id
    cf_idx = seed % len(CF_ACCOUNTS)
    gh_idx = seed % len(GH_ACCOUNTS)
    return cf_idx, gh_idx


# ── Routes ─────────────────────────────────────────────────────────────────────

async def handle_health(request):
    return web.Response(text="ok")


async def handle_me(request):
    tg_user = _get_user_from_request(request)
    if not tg_user:
        return _err("Unauthorized", 401)

    tg_id = int(tg_user["id"])
    user = db.get_or_create_user(tg_id, tg_user.get("first_name", ""))

    # assign accounts on first access
    if user["cf_account_idx"] is None:
        cf_idx, gh_idx = _assign_accounts(tg_id)
        db.set_user_accounts(tg_id, cf_idx, gh_idx)
        user = db.get_user(tg_id)

    active = db.is_user_active(user)
    pages  = db.get_user_pages(tg_id)

    return _ok({
        "telegram_id": tg_id,
        "name": user["name"],
        "active": active,
        "active_until": user["active_until"],
        "slot_quota": user["slot_quota"],
        "pages_used": len([p for p in pages if p["enabled"]]),
        "pages": [
            {
                "id": p["id"],
                "title": p["title"],
                "subdomain": p["subdomain"],
                "apk_mode": p["apk_mode"],
                "apk_url": p["apk_url"],
                "url": f"https://{p['subdomain']}.pages.dev",
                "created_at": p["created_at"],
            }
            for p in pages if p["enabled"]
        ],
    })


async def handle_redeem(request):
    tg_user = _get_user_from_request(request)
    if not tg_user:
        return _err("Unauthorized", 401)

    body = await request.json()
    key  = body.get("key", "").strip()
    if not key:
        return _err("key required")

    tg_id = int(tg_user["id"])
    db.get_or_create_user(tg_id, tg_user.get("first_name", ""))
    err = db.redeem_key(key, tg_id, tg_user.get("first_name", ""))
    if err:
        return _err(err)

    return _ok({"message": "Key redeemed! You now have access."})


async def handle_create_page(request):
    tg_user = _get_user_from_request(request)
    if not tg_user:
        return _err("Unauthorized", 401)

    tg_id = int(tg_user["id"])
    user  = db.get_or_create_user(tg_id, tg_user.get("first_name", ""))

    if not db.is_user_active(user):
        return _err("Your access has expired. Please redeem a key.")

    if user["cf_account_idx"] is None:
        cf_idx, gh_idx = _assign_accounts(tg_id)
        db.set_user_accounts(tg_id, cf_idx, gh_idx)
        user = db.get_user(tg_id)

    if db.count_user_pages(tg_id) >= user["slot_quota"]:
        return _err(f"Page limit reached ({user['slot_quota']} pages). Delete one first.")

    body     = await request.json()
    title    = body.get("title", "").strip() or "My App"
    apk_mode = body.get("apk_mode", "github")  # 'github' | 'url'
    apk_url  = body.get("apk_url", "").strip()

    cf_idx = user["cf_account_idx"]
    gh_idx = user["gh_account_idx"]

    # Resolve APK URL
    if apk_mode == "github":
        apk_url = await gh_get_latest_release_url(gh_idx)
        if not apk_url:
            return _err("No APK found in GitHub releases. Upload one first or use custom URL.")
    elif not apk_url:
        return _err("apk_url required when apk_mode=url")

    # Create placeholder page row to get an ID
    page_id = db.create_page(
        telegram_id=tg_id,
        subdomain="pending",
        title=title,
        apk_mode=apk_mode,
        apk_url=apk_url,
        cf_idx=cf_idx,
        gh_idx=gh_idx,
    )

    notify_base = WEBHOOK_HOST.rstrip("/")

    try:
        result = await cf_deploy_page(
            cf_idx=cf_idx,
            title=title,
            apk_url=apk_url,
            page_id=page_id,
            notify_base_url=notify_base,
        )
    except Exception as e:
        log.exception("CF deploy failed")
        db.disable_page(page_id)
        return _err(f"Deployment failed: {e}")

    # Update subdomain
    import sqlite3
    conn = db.get_conn()
    conn.execute(
        "UPDATE pages SET subdomain=? WHERE id=?",
        (result["project_name"], page_id)
    )
    conn.commit()
    conn.close()

    # D1 record (best effort)
    try:
        await cf_d1_insert(cf_idx, page_id, result["subdomain"], apk_url)
    except Exception:
        pass

    db.audit(tg_id, "create_page", f"page_id={page_id} url={result['url']}")

    return _ok({
        "page_id": page_id,
        "url": result["url"],
        "subdomain": result["project_name"],
        "title": title,
        "apk_url": apk_url,
    })


async def handle_delete_page(request):
    tg_user = _get_user_from_request(request)
    if not tg_user:
        return _err("Unauthorized", 401)

    tg_id   = int(tg_user["id"])
    body    = await request.json()
    page_id = int(body.get("page_id", 0))

    pages = db.get_user_pages(tg_id)
    page  = next((p for p in pages if p["id"] == page_id), None)
    if not page:
        return _err("Page not found.")

    cf_idx = page["cf_account_idx"]
    try:
        await cf_delete_page(cf_idx, page["subdomain"])
    except Exception as e:
        log.warning("CF delete failed: %s", e)

    db.disable_page(page_id)
    db.audit(tg_id, "delete_page", f"page_id={page_id}")
    return _ok({"message": "Page deleted."})


async def handle_download_notify(request):
    """
    Called by the landing page JS (or CF Worker) on APK download click.
    Fires Telegram notification to the page owner.
    """
    # Accept both internal (from worker with token) and direct (from page JS)
    body = await request.json()
    page_id = int(body.get("page_id", 0))
    if not page_id:
        return web.Response(text="ok")

    page = db.get_page_by_subdomain_or_id(page_id)
    if not page:
        return web.Response(text="ok")

    # Get owner telegram_id
    conn = db.get_conn()
    user = conn.execute(
        "SELECT telegram_id FROM users WHERE id=?", (page["user_id"],)
    ).fetchone()
    conn.close()

    if user:
        try:
            from bot import send_download_alert
            await send_download_alert(user["telegram_id"], page["title"], page["subdomain"])
        except Exception as e:
            log.warning("Telegram notify failed: %s", e)

    return web.Response(text="ok")


# ── Extra DB helper (needed by api.py) ────────────────────────────────────────

def _patch_db():
    """Monkey-patch db with get_page_by_subdomain_or_id."""
    def _get(page_id: int):
        conn = db.get_conn()
        row = conn.execute("SELECT * FROM pages WHERE id=?", (page_id,)).fetchone()
        conn.close()
        return dict(row) if row else None
    db.get_page_by_subdomain_or_id = _get

_patch_db()


# ── App factory ────────────────────────────────────────────────────────────────

def make_app() -> web.Application:
    app = web.Application()
    app.router.add_get("/health", handle_health)
    app.router.add_get("/api/me", handle_me)
    app.router.add_post("/api/redeem", handle_redeem)
    app.router.add_post("/api/pages/create", handle_create_page)
    app.router.add_post("/api/pages/delete", handle_delete_page)
    app.router.add_post("/download_notify", handle_download_notify)
    return app
