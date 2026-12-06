"""
api.py — aiohttp routes matching miniapp-review.html expectations
Routes all under /account/api/...
initData verified via Ed25519 Telegram public key (NOT HMAC bot token)
"""
import json
import hashlib
import time
import secrets
import logging
from urllib.parse import parse_qs, unquote

from aiohttp import web

import db
import cf
import gh
from config import (
    ADMIN_IDS, CF_ACCOUNTS as _CF_ENV, GH_ACCOUNTS as _GH_ENV,
    INTERNAL_TOKEN, MINI_APP_SECRET
)


def _get_cf_accounts():
    """CF accounts from DB if set, else .env fallback."""
    raw = db.get_config("cf_accounts")
    if raw:
        try:
            return json.loads(raw)
        except Exception:
            pass
    return _CF_ENV


def _get_gh_accounts():
    """GH accounts from DB if set, else .env fallback."""
    raw = db.get_config("gh_accounts")
    if raw:
        try:
            return json.loads(raw)
        except Exception:
            pass
    return _GH_ENV

logger = logging.getLogger(__name__)

# Ed25519 Telegram public key (fixed by Telegram)
TELEGRAM_ED25519_KEY_HEX = "e7bf03a2fa4602af4580703d88dda5bb59f32ed8b02a56c187fe7d34caed242d"

routes = web.RouteTableDef()


# ── initData verification ─────────────────────────────────────────────────────

def _verify_initdata(init_data: str) -> dict | None:
    """
    Verify Telegram Mini App initData using Ed25519 public key.
    Returns parsed user dict on success, None on failure.
    """
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
        from cryptography.exceptions import InvalidSignature
        import base64

        params = parse_qs(init_data, keep_blank_values=True)

        # Extract signature
        sig_b64 = params.get("signature", [None])[0]
        if not sig_b64:
            return None

        # Build data-check-string using RAW (non-decoded) pairs, excluding signature
        raw_pairs = []
        for pair in init_data.split("&"):
            if "=" not in pair:
                continue
            k, _, v = pair.partition("=")
            if k == "signature":
                continue
            raw_pairs.append(f"{k}={v}")
        raw_pairs.sort()
        data_check = "\n".join(raw_pairs)

        # Message format: "WebAppData\n{data_check_string}"
        message = f"WebAppData\n{data_check}".encode()

        # Verify Ed25519 signature
        pub_key_bytes = bytes.fromhex(TELEGRAM_ED25519_KEY_HEX)
        pub_key = Ed25519PublicKey.from_public_bytes(pub_key_bytes)
        sig_bytes = base64.urlsafe_b64decode(sig_b64 + "==")
        pub_key.verify(sig_bytes, message)

        # Parse user
        user_json = params.get("user", [None])[0]
        if not user_json:
            return None
        user = json.loads(unquote(user_json))

        # Check auth_date freshness (allow 1h)
        auth_date = int(params.get("auth_date", ["0"])[0])
        if time.time() - auth_date > 3600:
            return None

        return user

    except Exception:
        return None


def _verify_initdata_hmac(init_data: str, bot_token: str) -> dict | None:
    """
    HMAC-SHA256 verification using bot token (standard Telegram Mini App method).
    Uses raw (URL-encoded) values in data-check-string, matching Telegram's hash.
    """
    try:
        import hmac as hmac_module

        # Parse raw pairs without URL-decoding (Telegram hashes raw values)
        hash_val = None
        pairs = []
        for pair in init_data.split("&"):
            if "=" not in pair:
                continue
            k, _, v = pair.partition("=")
            if k == "hash":
                hash_val = v
            else:
                pairs.append(f"{k}={v}")

        if not hash_val:
            return None

        pairs.sort()
        data_check = "\n".join(pairs)

        secret = hmac_module.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
        expected = hmac_module.new(secret, data_check.encode(), hashlib.sha256).hexdigest()

        if not hmac_module.compare_digest(hash_val, expected):
            return None

        # Decode user field after verification passes
        params = parse_qs(init_data, keep_blank_values=True)
        user_json = params.get("user", [None])[0]
        if not user_json:
            return None
        user = json.loads(user_json)
        return user

    except Exception:
        return None


async def _auth(request: web.Request) -> tuple[dict | None, dict | None]:
    """
    Authenticate request. Returns (telegram_user, db_user) or (None, None).
    Tries Ed25519 first, falls back to HMAC if MINI_APP_SECRET set.
    """
    try:
        body = await request.json()
    except Exception:
        return None, None

    # Frontend sends either 'init_data' or 'initData'
    init_data = body.get("init_data") or body.get("initData", "")
    if not init_data:
        return None, None

    tg_user = _verify_initdata(init_data)

    if tg_user is None and MINI_APP_SECRET:
        tg_user = _verify_initdata_hmac(init_data, MINI_APP_SECRET)

    if tg_user is None:
        # Debug: test HMAC with signature INCLUDED in data-check-string
        import hmac as _hmac
        _pairs_with_sig = []
        _pairs_no_sig = []
        _hash_val = None
        for _pair in init_data.split("&"):
            if "=" not in _pair:
                continue
            _k, _, _v = _pair.partition("=")
            if _k == "hash":
                _hash_val = _v
            else:
                _pairs_with_sig.append(f"{_k}={_v}")
                if _k != "signature":
                    _pairs_no_sig.append(f"{_k}={_v}")
        _pairs_with_sig.sort()
        _pairs_no_sig.sort()
        _secret = _hmac.new(b"WebAppData", MINI_APP_SECRET.encode(), __import__("hashlib").sha256).digest()
        _exp_with = _hmac.new(_secret, "\n".join(_pairs_with_sig).encode(), __import__("hashlib").sha256).hexdigest()
        _exp_no = _hmac.new(_secret, "\n".join(_pairs_no_sig).encode(), __import__("hashlib").sha256).hexdigest()
        logger.warning("Auth failed. len=%d hash_match_with_sig=%s hash_match_no_sig=%s init_data=%r",
                       len(init_data),
                       _hash_val == _exp_with if _hash_val else "no_hash",
                       _hash_val == _exp_no if _hash_val else "no_hash",
                       init_data)
        return None, None

    tg_id = int(tg_user["id"])
    name = tg_user.get("first_name", "") + " " + tg_user.get("last_name", "")
    db_user = db.get_or_create_user(tg_id, name.strip())

    # Assign CF/GH accounts deterministically if not yet assigned
    cf_accs = _get_cf_accounts()
    gh_accs = _get_gh_accounts()
    if db_user["cf_account_idx"] is None and cf_accs:
        cf_idx = tg_id % len(cf_accs)
        gh_idx = tg_id % len(gh_accs) if gh_accs else 0
        db.set_user_accounts(tg_id, cf_idx, gh_idx)
        db_user["cf_account_idx"] = cf_idx
        db_user["gh_account_idx"] = gh_idx

    return tg_user, db_user


def _is_owner(tg_id: int) -> bool:
    return tg_id in ADMIN_IDS


# ── Helper: format user for response ─────────────────────────────────────────

def _fmt_user(db_user: dict, tg_user: dict) -> dict:
    tg_id = db_user["telegram_id"]
    active = db.is_user_active(db_user)
    pages = db.get_user_pages(tg_id)
    lifetime = db.get_user_lifetime_stats(tg_id)

    return {
        "telegram_id": tg_id,
        "name": db_user.get("name", ""),
        "active": active,
        "active_until": db_user["active_until"],
        "slot_quota": db_user["slot_quota"],
        "pages_used": len([p for p in pages if p["enabled"]]),
        "pages_created": lifetime["pages_created"],
        "total_views": lifetime["total_views"],
        "total_downloads": lifetime["total_downloads"],
        "cf_account_idx": db_user.get("cf_account_idx"),
        "gh_account_idx": db_user.get("gh_account_idx"),
    }


# ── Routes ────────────────────────────────────────────────────────────────────

@routes.post("/account/api/account")
async def api_account(request: web.Request):
    """
    Main account info endpoint.
    Returns role, account data, preferences, analytics.
    """
    tg_user, db_user = await _auth(request)
    if db_user is None:
        return web.json_response({"error": "Unauthorized"}, status=401)

    tg_id = db_user["telegram_id"]
    role = "owner" if _is_owner(tg_id) else "user"

    account = _fmt_user(db_user, tg_user)

    # Preferences (stored as JSON in a simple way — just return defaults for now)
    preferences = {
        "notifications": True,
        "theme": "system",
    }

    response = {
        "role": role,
        "account": account,
        "preferences": preferences,
    }

    # Owner gets platform-wide stats
    if role == "owner":
        response["overall_accounts"] = db.get_platform_stats()

    return web.json_response(response)


@routes.post("/account/api/preferences")
async def api_preferences(request: web.Request):
    """Save user preferences (placeholder — extend as needed)."""
    tg_user, db_user = await _auth(request)
    if db_user is None:
        return web.json_response({"error": "Unauthorized"}, status=401)

    # For now just ack — extend to actually store prefs if needed
    return web.json_response({"ok": True})


@routes.post("/account/api/pages")
async def api_pages(request: web.Request):
    """List user's pages with stats."""
    tg_user, db_user = await _auth(request)
    if db_user is None:
        return web.json_response({"error": "Unauthorized"}, status=401)

    tg_id = db_user["telegram_id"]
    pages = db.get_user_pages(tg_id)

    result = []
    for p in pages:
        stats = db.get_page_stats(p["id"])
        result.append({
            "id": p["id"],
            "subdomain": p["subdomain"],
            "title": p["title"],
            "apk_mode": p["apk_mode"],
            "apk_url": p["apk_url"],
            "enabled": bool(p["enabled"]),
            "created_at": p["created_at"],
            "views": stats["views"],
            "downloads": stats["downloads"],
            "url": f"https://{p['subdomain']}.pages.dev",
        })

    return web.json_response({"pages": result})


@routes.post("/account/api/pages/create")
async def api_pages_create(request: web.Request):
    """
    Deploy a new landing page.
    Body: initData, title, apk_mode ('github'|'custom'), apk_url (if custom),
          apk_file (base64 if uploading APK directly — optional)
    """
    tg_user, db_user = await _auth(request)
    if db_user is None:
        return web.json_response({"error": "Unauthorized"}, status=401)

    tg_id = db_user["telegram_id"]

    if not db.is_user_active(db_user):
        return web.json_response({"error": "Subscription expired or account suspended."}, status=403)

    # Check slot quota
    used = db.count_user_pages(tg_id)
    if used >= db_user["slot_quota"]:
        return web.json_response({"error": f"Slot limit reached ({used}/{db_user['slot_quota']})."}, status=403)

    body = await request.json()
    title = body.get("title", "").strip()
    apk_mode = body.get("apk_mode", "github")  # 'github' | 'custom'
    custom_url = body.get("apk_url", "").strip()
    apk_b64 = body.get("apk_file", "")          # base64-encoded APK bytes

    if not title:
        return web.json_response({"error": "title required."}, status=400)

    cf_accs = _get_cf_accounts()
    gh_accs = _get_gh_accounts()
    if not cf_accs:
        return web.json_response({"error": "CF not configured. Owner must add CF accounts in Settings."}, status=503)
    cf_idx = db_user.get("cf_account_idx") or (tg_id % len(cf_accs))
    gh_idx = db_user.get("gh_account_idx") or (tg_id % len(gh_accs)) if gh_accs else 0

    apk_url = ""
    gh_release_id = ""

    try:
        if apk_mode == "custom":
            if not custom_url:
                return web.json_response({"error": "apk_url required for custom mode."}, status=400)
            apk_url = custom_url

        elif apk_mode == "github":
            if apk_b64 and GH_ACCOUNTS:
                import base64
                apk_bytes = base64.b64decode(apk_b64)
                tag = f"release-{int(time.time())}"
                rel = await gh.gh_create_release(gh_idx, tag, title)
                gh_release_id = str(rel["id"])
                fname = f"{title.replace(' ', '_')}.apk"
                apk_url = await gh.gh_upload_apk(gh_idx, rel["id"], apk_bytes, fname)
            else:
                # No APK supplied yet — page created without install link (can update later)
                apk_url = ""

        # Create a placeholder page_id row first to get the ID for notify_url
        page_id = db.create_page(
            tg_id, subdomain="pending", project_name="pending",
            title=title, apk_mode=apk_mode, apk_url=apk_url,
            cf_idx=cf_idx, gh_idx=gh_idx
        )

        # Build notify URL using request host
        scheme = "https" if request.secure else "http"
        notify_base = f"{scheme}://{request.host}"

        # Deploy to Cloudflare Pages
        subdomain, project_name = await cf.cf_deploy_page(
            cf_idx=cf_idx,
            title=title,
            apk_url=apk_url,
            page_id=page_id,
            notify_base_url=notify_base,
        )

        # Update the row with real subdomain
        db.update_page_subdomain(page_id, subdomain, project_name)
        db.audit(tg_id, "create_page", f"id={page_id} subdomain={subdomain}")

        return web.json_response({
            "ok": True,
            "page_id": page_id,
            "subdomain": subdomain,
            "url": f"https://{subdomain}.pages.dev",
            "apk_url": apk_url,
        })

    except Exception as e:
        logger.exception("create_page error")
        return web.json_response({"error": str(e)}, status=500)


@routes.post("/account/api/pages/delete")
async def api_pages_delete(request: web.Request):
    """Delete (disable) a page."""
    tg_user, db_user = await _auth(request)
    if db_user is None:
        return web.json_response({"error": "Unauthorized"}, status=401)

    body = await request.json()
    page_id = body.get("page_id")
    if not page_id:
        return web.json_response({"error": "page_id required."}, status=400)

    tg_id = db_user["telegram_id"]
    page = db.get_page_by_id(int(page_id))
    if not page:
        return web.json_response({"error": "Page not found."}, status=404)

    # Check ownership (admin can delete any)
    user = db.get_user(tg_id)
    if not _is_owner(tg_id):
        pages = db.get_user_pages(tg_id)
        if not any(p["id"] == int(page_id) for p in pages):
            return web.json_response({"error": "Not your page."}, status=403)

    try:
        cf_idx = page["cf_account_idx"]
        project_name = page.get("project_name", "")
        if project_name and project_name != "pending":
            await cf.cf_delete_page(cf_idx, project_name)
    except Exception as e:
        logger.warning(f"CF delete failed: {e}")

    db.disable_page(int(page_id))
    db.audit(tg_id, "delete_page", f"id={page_id}")

    return web.json_response({"ok": True})


@routes.post("/account/api/pages/update-apk")
async def api_pages_update_apk(request: web.Request):
    """
    Update APK URL for existing page (upload new APK or change custom URL).
    Body: initData, page_id, apk_mode, apk_url (custom) or apk_file (base64)
    """
    tg_user, db_user = await _auth(request)
    if db_user is None:
        return web.json_response({"error": "Unauthorized"}, status=401)

    body = await request.json()
    page_id = int(body.get("page_id", 0))
    apk_mode = body.get("apk_mode", "custom")
    custom_url = body.get("apk_url", "").strip()
    apk_b64 = body.get("apk_file", "")

    tg_id = db_user["telegram_id"]
    page = db.get_page_by_id(page_id)
    if not page:
        return web.json_response({"error": "Page not found."}, status=404)

    if not _is_owner(tg_id):
        pages = db.get_user_pages(tg_id)
        if not any(p["id"] == page_id for p in pages):
            return web.json_response({"error": "Not your page."}, status=403)

    gh_idx = page["gh_account_idx"]
    apk_url = ""

    try:
        if apk_mode == "custom":
            apk_url = custom_url
        elif apk_mode == "github" and apk_b64:
            import base64
            apk_bytes = base64.b64decode(apk_b64)
            tag = f"release-{int(time.time())}"
            rel = await gh.gh_create_release(gh_idx, tag, page["title"])
            fname = f"{page['title'].replace(' ','_')}.apk"
            apk_url = await gh.gh_upload_apk(gh_idx, rel["id"], apk_bytes, fname)

        # Redeploy CF page with new APK URL
        scheme = "https" if request.secure else "http"
        notify_base = f"{scheme}://{request.host}"
        await cf.cf_deploy_page(
            cf_idx=page["cf_account_idx"],
            title=page["title"],
            apk_url=apk_url,
            page_id=page_id,
            notify_base_url=notify_base,
        )

        # Update DB
        conn = db.get_conn()
        conn.execute("UPDATE pages SET apk_url=?, apk_mode=? WHERE id=?", (apk_url, apk_mode, page_id))
        conn.commit()
        conn.close()

        return web.json_response({"ok": True, "apk_url": apk_url})
    except Exception as e:
        logger.exception("update_apk error")
        return web.json_response({"error": str(e)}, status=500)


@routes.post("/account/api/redeem")
async def api_redeem(request: web.Request):
    """Redeem an access key."""
    tg_user, db_user = await _auth(request)
    if db_user is None:
        return web.json_response({"error": "Unauthorized"}, status=401)

    body = await request.json()
    key = body.get("key", "").strip()
    if not key:
        return web.json_response({"error": "key required."}, status=400)

    tg_id = db_user["telegram_id"]
    name = db_user.get("name", "")
    err = db.redeem_key(key, tg_id, name)
    if err:
        return web.json_response({"error": err}, status=400)

    db.audit(tg_id, "redeem_key", key[:8] + "***")
    return web.json_response({"ok": True})


# ── Admin / Owner endpoints ───────────────────────────────────────────────────

@routes.post("/account/api/operations")
async def api_operations(request: web.Request):
    """Owner-only: platform-wide stats + ops."""
    tg_user, db_user = await _auth(request)
    if db_user is None:
        return web.json_response({"error": "Unauthorized"}, status=401)
    if not _is_owner(db_user["telegram_id"]):
        return web.json_response({"error": "Forbidden"}, status=403)

    stats = db.get_platform_stats()
    return web.json_response({"ok": True, "stats": stats})


@routes.post("/account/api/security/inventory")
async def api_security_inventory(request: web.Request):
    """Owner-only: paginated user/key listing."""
    tg_user, db_user = await _auth(request)
    if db_user is None:
        return web.json_response({"error": "Unauthorized"}, status=401)
    if not _is_owner(db_user["telegram_id"]):
        return web.json_response({"error": "Forbidden"}, status=403)

    body = await request.json()
    page_num = int(body.get("page", 1))
    limit = 25
    offset = (page_num - 1) * limit

    users, has_more_users = db.get_all_users_paginated(offset, limit)
    keys, has_more_keys = db.get_all_keys_paginated(offset, limit)

    return web.json_response({
        "users": users,
        "keys": keys,
        "has_more": has_more_users or has_more_keys,
        "page": page_num,
    })


@routes.post("/account/api/security/genkey")
async def api_genkey(request: web.Request):
    """Owner-only: generate an access key."""
    tg_user, db_user = await _auth(request)
    if db_user is None:
        return web.json_response({"error": "Unauthorized"}, status=401)
    if not _is_owner(db_user["telegram_id"]):
        return web.json_response({"error": "Forbidden"}, status=403)

    body = await request.json()
    duration_days = int(body.get("duration_days", 30))
    slot_quota = int(body.get("slot_quota", 2))
    uses = int(body.get("uses", 1))

    raw = db.create_access_key(duration_days, slot_quota, uses)
    db.audit(db_user["telegram_id"], "genkey", f"days={duration_days} uses={uses}")
    return web.json_response({"ok": True, "key": raw})


@routes.post("/account/api/security/suspend")
async def api_suspend(request: web.Request):
    """Owner-only: suspend/unsuspend a user."""
    tg_user, db_user = await _auth(request)
    if db_user is None:
        return web.json_response({"error": "Unauthorized"}, status=401)
    if not _is_owner(db_user["telegram_id"]):
        return web.json_response({"error": "Forbidden"}, status=403)

    body = await request.json()
    target_id = int(body.get("telegram_id", 0))
    suspend = bool(body.get("suspend", True))

    conn = db.get_conn()
    conn.execute("UPDATE users SET suspended=? WHERE telegram_id=?", (1 if suspend else 0, target_id))
    conn.commit()
    conn.close()

    action = "suspend" if suspend else "unsuspend"
    db.audit(db_user["telegram_id"], action, f"target={target_id}")
    return web.json_response({"ok": True})


@routes.post("/account/api/onboarding/status")
async def api_onboarding_status(request: web.Request):
    """Check onboarding/access status."""
    tg_user, db_user = await _auth(request)
    if db_user is None:
        return web.json_response({"error": "Unauthorized"}, status=401)

    active = db.is_user_active(db_user)
    return web.json_response({
        "active": active,
        "active_until": db_user["active_until"],
        "suspended": bool(db_user["suspended"]),
    })


@routes.post("/account/api/onboarding/request")
async def api_onboarding_request(request: web.Request):
    """User requests access (for onboarding queue)."""
    tg_user, db_user = await _auth(request)
    if db_user is None:
        return web.json_response({"error": "Unauthorized"}, status=401)

    # Log the request
    db.audit(db_user["telegram_id"], "onboarding_request", "")
    return web.json_response({"ok": True, "queued": True})


@routes.post("/account/api/onboarding/queue")
async def api_onboarding_queue(request: web.Request):
    """Owner-only: view onboarding queue (users with expired/no access)."""
    tg_user, db_user = await _auth(request)
    if db_user is None:
        return web.json_response({"error": "Unauthorized"}, status=401)
    if not _is_owner(db_user["telegram_id"]):
        return web.json_response({"error": "Forbidden"}, status=403)

    now = int(time.time())
    conn = db.get_conn()
    rows = conn.execute(
        "SELECT telegram_id, name, active_until FROM users WHERE active_until<=? AND suspended=0 ORDER BY id DESC LIMIT 50",
        (now,)
    ).fetchall()
    conn.close()

    return web.json_response({"queue": [dict(r) for r in rows]})


@routes.post("/account/api/onboarding/decision")
async def api_onboarding_decision(request: web.Request):
    """Owner-only: approve/deny onboarding request."""
    tg_user, db_user = await _auth(request)
    if db_user is None:
        return web.json_response({"error": "Unauthorized"}, status=401)
    if not _is_owner(db_user["telegram_id"]):
        return web.json_response({"error": "Forbidden"}, status=403)

    body = await request.json()
    target_id = int(body.get("telegram_id", 0))
    approved = bool(body.get("approved", False))
    duration_days = int(body.get("duration_days", 30))

    if approved:
        active_until = int(time.time()) + 60 * 60 * 24 * duration_days
        conn = db.get_conn()
        conn.execute(
            "UPDATE users SET active_until=?, suspended=0 WHERE telegram_id=?",
            (active_until, target_id)
        )
        conn.commit()
        conn.close()

    db.audit(db_user["telegram_id"], "onboarding_decision",
             f"target={target_id} approved={approved} days={duration_days}")
    return web.json_response({"ok": True})


@routes.post("/account/api/settings/cf-config")
async def api_settings_cf(request: web.Request):
    """
    Owner-only: save Cloudflare accounts config to DB.
    Body: initData, cf_accounts (list of {api_token, account_id, ...})
    """
    tg_user, db_user = await _auth(request)
    if db_user is None:
        return web.json_response({"error": "Unauthorized"}, status=401)
    if not _is_owner(db_user["telegram_id"]):
        return web.json_response({"error": "Forbidden"}, status=403)

    body = await request.json()
    cf_accounts = body.get("cf_accounts")
    if not isinstance(cf_accounts, list) or not cf_accounts:
        return web.json_response({"error": "cf_accounts must be a non-empty list."}, status=400)

    db.set_config("cf_accounts", json.dumps(cf_accounts))
    db.audit(db_user["telegram_id"], "set_cf_config", f"count={len(cf_accounts)}")
    return web.json_response({"ok": True, "count": len(cf_accounts)})


@routes.post("/account/api/settings/gh-config")
async def api_settings_gh(request: web.Request):
    """
    Owner-only: save GitHub accounts config to DB.
    Body: initData, gh_accounts (list of {token, owner, repo, ...})
    """
    tg_user, db_user = await _auth(request)
    if db_user is None:
        return web.json_response({"error": "Unauthorized"}, status=401)
    if not _is_owner(db_user["telegram_id"]):
        return web.json_response({"error": "Forbidden"}, status=403)

    body = await request.json()
    gh_accounts = body.get("gh_accounts")
    if not isinstance(gh_accounts, list) or not gh_accounts:
        return web.json_response({"error": "gh_accounts must be a non-empty list."}, status=400)

    db.set_config("gh_accounts", json.dumps(gh_accounts))
    db.audit(db_user["telegram_id"], "set_gh_config", f"count={len(gh_accounts)}")
    return web.json_response({"ok": True, "count": len(gh_accounts)})


@routes.post("/account/api/settings/config-status")
async def api_settings_status(request: web.Request):
    """Return how many CF/GH accounts are stored (no secrets)."""
    tg_user, db_user = await _auth(request)
    if db_user is None:
        return web.json_response({"error": "Unauthorized"}, status=401)
    if not _is_owner(db_user["telegram_id"]):
        return web.json_response({"error": "Forbidden"}, status=403)

    cf_raw = db.get_config("cf_accounts")
    gh_raw = db.get_config("gh_accounts")

    cf_count = len(json.loads(cf_raw)) if cf_raw else 0
    gh_count = len(json.loads(gh_raw)) if gh_raw else 0

    return web.json_response({"cf_count": cf_count, "gh_count": gh_count})


@routes.post("/account/api/security/release-review")
async def api_release_review(request: web.Request):
    """Owner-only: review/list page releases."""
    tg_user, db_user = await _auth(request)
    if db_user is None:
        return web.json_response({"error": "Unauthorized"}, status=401)
    if not _is_owner(db_user["telegram_id"]):
        return web.json_response({"error": "Forbidden"}, status=403)

    conn = db.get_conn()
    rows = conn.execute(
        "SELECT p.id, p.subdomain, p.title, p.apk_url, p.enabled, u.telegram_id FROM pages p JOIN users u ON u.id=p.user_id ORDER BY p.id DESC LIMIT 50"
    ).fetchall()
    conn.close()

    return web.json_response({"releases": [dict(r) for r in rows]})


# ── Download notify ────────────────────────────────────────────────────────────

@routes.post("/download_notify")
async def download_notify(request: web.Request):
    """
    Called by landing page JS when user clicks install button.
    Increments download counter + notifies page owner via bot.
    Auth: INTERNAL_TOKEN header OR query param.
    """
    token = request.headers.get("X-Internal-Token") or request.rel_url.query.get("token", "")
    if token != INTERNAL_TOKEN:
        return web.json_response({"error": "Unauthorized"}, status=401)

    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "bad json"}, status=400)

    page_id = body.get("page_id")
    if not page_id:
        return web.json_response({"error": "page_id required"}, status=400)

    page = db.get_page_by_id(int(page_id))
    if not page:
        return web.json_response({"error": "page not found"}, status=404)

    # Record download event
    db.record_event(int(page_id), "download")

    # Notify owner async (don't block response)
    try:
        from bot import send_download_alert
        import asyncio
        # Get user's telegram_id from page
        conn = db.get_conn()
        row = conn.execute(
            "SELECT u.telegram_id FROM users u JOIN pages p ON p.user_id=u.id WHERE p.id=?",
            (int(page_id),)
        ).fetchone()
        conn.close()
        if row:
            asyncio.create_task(send_download_alert(
                row["telegram_id"],
                page["title"],
                page["subdomain"]
            ))
    except Exception as e:
        logger.warning(f"download alert failed: {e}")

    return web.json_response({"ok": True})


@routes.post("/view_notify")
async def view_notify(request: web.Request):
    """
    Called by landing page JS on page load to track views.
    Auth: INTERNAL_TOKEN.
    """
    token = request.headers.get("X-Internal-Token") or request.rel_url.query.get("token", "")
    if token != INTERNAL_TOKEN:
        return web.json_response({"error": "Unauthorized"}, status=401)

    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "bad json"}, status=400)

    page_id = body.get("page_id")
    if not page_id:
        return web.json_response({"error": "page_id required"}, status=400)

    db.record_event(int(page_id), "view")
    return web.json_response({"ok": True})


@routes.get("/health")
async def health(request: web.Request):
    return web.json_response({"ok": True, "ts": int(time.time())})


def build_app() -> web.Application:
    app = web.Application()
    app.add_routes(routes)
    return app

# alias for main.py import
make_app = build_app
