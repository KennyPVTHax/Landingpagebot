"""BranchWeb account portal: read-only account data and personal preferences.

No access grants, APK operations, URL handling, tracking, credentials or external
provider integration. Telegram public-key validation does not trust the bot token.
Mount only behind HTTPS at /account/; the ASGI listener must stay on loopback.
"""
import base64
import json
import os
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from urllib.parse import parse_qsl
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal
from account_preferences import Preferences
from workspace_api import read_summary

TELEGRAM_KEY = bytes.fromhex("e7bf03a2fa4602af4580703d88dda5bb59f32ed8b02a56c187fe7d34caed242d")

def verify(raw, bot_id, *, public_key=TELEGRAM_KEY, now=None):
    try:
        if not raw or len(raw)>16384 or not 0<bot_id<2**52:
            raise ValueError()
        pairs=parse_qsl(raw,keep_blank_values=True,strict_parsing=True,max_num_fields=64,encoding="utf-8",errors="strict")
        fields=dict(pairs)
        if len(fields)!=len(pairs):
            raise ValueError()
        signature=fields.pop("signature")
        fields.pop("hash",None)
        if not re.fullmatch(r"[A-Za-z0-9_-]{86}={0,2}",signature):
            raise ValueError()
        sig=base64.urlsafe_b64decode(signature.rstrip("=")+"==")
        message=str(bot_id)+":WebAppData\n"+"\n".join(f"{k}={v}" for k,v in sorted(fields.items()))
        Ed25519PublicKey.from_public_bytes(public_key).verify(sig,message.encode())
        clock=int(time.time()) if now is None else now
        if not -30<=clock-int(fields["auth_date"])<=300:
            raise ValueError()
        uid=json.loads(fields["user"])["id"]
        if type(uid) is not int or not 0<uid<2**52:
            raise ValueError()
        return uid
    except (ValueError,KeyError,TypeError,OverflowError,InvalidSignature) as exc:
        raise ValueError("Invalid or expired Telegram signature") from exc

def account(database, uid):
    with closing(sqlite3.connect(Path(database).resolve().as_uri()+"?mode=ro",uri=True,timeout=3)) as db:
        db.execute("PRAGMA query_only=ON")
        row=db.execute("SELECT active_until,suspended FROM users WHERE telegram_id=?",(uid,)).fetchone()
    return {"registered":row is not None,"active":bool(row and not row[1] and row[0]>int(time.time())),
            "expires_at":row[0] if row else None,"suspended":bool(row and row[1])}

class Request(BaseModel):
    model_config=ConfigDict(extra="forbid")
    init_data:str=Field(min_length=1,max_length=16384)

class InventoryRequest(Request):
    offset:int=Field(default=0,ge=0,le=1000000,strict=True)

class PreferenceRequest(Request):
    own_activity_notifications:bool=Field(strict=True)
    timezone:Literal["Asia/Kolkata","UTC"]

def make_app(bot_id,owners,database,preferences,*,public_key=TELEGRAM_KEY):
    if not owners or not 0<bot_id<2**52:
        raise ValueError("Bot ID and owner allowlist required")
    store=Preferences(preferences)
    app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
    @app.middleware("http")
    async def headers(request,call_next):
        r=await call_next(request)
        r.headers["Cache-Control"]="no-store"
        r.headers["X-Content-Type-Options"]="nosniff"
        r.headers["Referrer-Policy"]="no-referrer"
        return r
    @app.exception_handler(RequestValidationError)
    async def invalid_request(request, exc):
        # Never reflect signed Telegram initialization data in validation responses.
        return JSONResponse({"detail":"Invalid request"},status_code=422)

    def actor(data):
        try:
            return verify(data.init_data,bot_id,public_key=public_key)
        except ValueError:
            raise HTTPException(401,"Reopen Mini App from Telegram") from None
    @app.get("/",response_class=HTMLResponse)
    def index():
        return Path(__file__).with_name("account-portal.html").read_text(encoding="utf-8")
    @app.get("/health")
    def health():
        try:
            with closing(sqlite3.connect(Path(database).resolve().as_uri()+"?mode=ro",uri=True,timeout=3)) as db:
                db.execute("PRAGMA query_only=ON")
                db.execute("SELECT telegram_id,active_until,suspended FROM users LIMIT 0")
                db.execute("SELECT id FROM audit LIMIT 0")
            with closing(sqlite3.connect(Path(preferences).resolve().as_uri()+"?mode=ro",uri=True,timeout=3)) as db:
                db.execute("SELECT actor_id,timezone,own_activity_notifications FROM account_preferences LIMIT 0")
        except (OSError,sqlite3.Error):
            return JSONResponse({"ok":False,"mode":"account-portal"},status_code=503)
        return {"ok":True,"mode":"account-portal"}
    @app.post("/api/account")
    def get_account(data:Request):
        uid=actor(data)
        try:
            result={"role":"owner" if uid in owners else "user","account":account(database,uid),"preferences":store.get(uid)}
            if uid in owners:
                result["overall_accounts"]=read_summary(Path(database))
            return result
        except sqlite3.Error:
            raise HTTPException(503,"Account database unavailable") from None
    @app.post("/api/operations")
    def operations(data:Request):
        if actor(data) not in owners:
            raise HTTPException(403,"Owner access required")
        try:
            with closing(sqlite3.connect(Path(database).resolve().as_uri()+"?mode=ro",uri=True,timeout=3)) as db:
                db.execute("PRAGMA query_only=ON")
                db.execute("BEGIN")
                actions=("issue","redeem","grant","setexpiry","suspend","revoke_key")
                # Only counts of known actions; no raw audit descriptions or identities.
                counts={a:db.execute("SELECT COUNT(*) FROM audit WHERE action=?",(a,)).fetchone()[0] for a in actions}
                total=db.execute("SELECT COUNT(*) FROM audit").fetchone()[0]
                counts["other"]=total-sum(counts.values())
                available=db.execute("SELECT COUNT(*) FROM access_keys WHERE remaining>0 AND expires_at>?",(int(time.time()),)).fetchone()[0]
            return {"database":"readable","available_keys":available,"audit_counts":counts}
        except (OSError,sqlite3.Error):
            raise HTTPException(503,"Operations data unavailable") from None

    @app.post("/api/security/release-review")
    def release_review(data:Request):
        if actor(data) not in owners:
            raise HTTPException(403,"Owner access required")
        try:
            with closing(sqlite3.connect(Path(database).resolve().as_uri()+"?mode=ro",uri=True,timeout=3)) as db:
                db.execute("PRAGMA query_only=ON")
                db.execute("BEGIN")
                total=0
                incomplete=0
                for digest,package,signer,size in db.execute("SELECT sha256,package_name,signer_sha256,size_bytes FROM releases"):
                    total+=1
                    if (not re.fullmatch(r"[0-9a-fA-F]{64}",digest or "")
                        or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*(?:\\.[A-Za-z][A-Za-z0-9_]*)+",package or "")
                        or not re.fullmatch(r"[0-9a-fA-F]{64}",(signer or "").replace(":",""))
                        or not isinstance(size,int) or size<=0):
                        incomplete+=1
                mismatches=db.execute("""
                    SELECT COUNT(*) FROM slots AS s
                    LEFT JOIN releases AS r ON r.id=s.approved_release_id
                    WHERE s.approved_release_id IS NOT NULL
                      AND (r.id IS NULL OR r.owner_id IS NOT s.owner_id OR r.slot_id IS NOT s.id)
                """).fetchone()[0]
                inactive=db.execute("""
                    SELECT COUNT(*) FROM slots AS s
                    LEFT JOIN users AS u ON u.id=s.owner_id
                    WHERE s.enabled=1
                      AND (u.id IS NULL OR u.suspended=1 OR u.active_until<=?)
                """,(int(time.time()),)).fetchone()[0]
            # Stored metadata is not proof that a file or publisher was verified.
            # No independent authorization source is configured in this service.
            return {"release_records":total,"incomplete_metadata":incomplete,
                    "inconsistent_approval_references":mismatches,
                    "enabled_slots_with_inactive_accounts":inactive,
                    "publisher_authorization":"not_established",
                    "independently_verified_releases":0,
                    "publishing_enabled":False}
        except (OSError,sqlite3.Error):
            raise HTTPException(503,"Release safety review unavailable") from None

    @app.post("/api/security/inventory")
    def security_inventory(data:InventoryRequest):
        if actor(data) not in owners:
            raise HTTPException(403,"Owner access required")
        try:
            with closing(sqlite3.connect(Path(database).resolve().as_uri()+"?mode=ro",uri=True,timeout=3)) as db:
                db.execute("PRAGMA query_only=ON")
                db.execute("BEGIN")
                # Metadata only. Never return names, key hashes, raw credentials,
                # Telegram init data, release URLs or audit descriptions.
                users=db.execute("SELECT telegram_id,active_until,suspended FROM users ORDER BY telegram_id LIMIT 26 OFFSET ?",(data.offset,)).fetchall()
                keys=db.execute("SELECT id,duration_days,remaining,expires_at FROM access_keys ORDER BY id DESC LIMIT 26 OFFSET ?",(data.offset,)).fetchall()
                now=int(time.time())
                return {"accounts":[{"telegram_id":u[0],"expires_at":u[1],"status":"suspended" if u[2] else "active" if u[1]>now else "expired"} for u in users[:25]],
                        "keys":[{"id":k[0],"duration_days":k[1],"remaining":k[2],"expires_at":k[3],"status":"expired" if k[3]<=now else "unavailable" if k[2]<=0 else "available"} for k in keys[:25]],
                        "has_more":len(users)>25 or len(keys)>25}
        except (OSError,sqlite3.Error):
            raise HTTPException(503,"Security inventory unavailable") from None

    @app.post("/api/preferences")
    def update_preferences(data:PreferenceRequest):
        uid=actor(data)
        try:
            return store.set(uid,own_activity_notifications=data.own_activity_notifications,timezone=data.timezone)
        except sqlite3.Error:
            raise HTTPException(503,"Settings database unavailable") from None
    return app

def configured_app():
    return make_app(int(os.environ["BRANCHWEB_BOT_ID"]),
                    frozenset(int(v) for v in os.environ["BRANCHWEB_OWNER_IDS"].split(",")),
                    Path(os.environ["BRANCHWEB_ACCOUNT_DB"]),Path(os.environ["BRANCHWEB_PREF_DB"]))
