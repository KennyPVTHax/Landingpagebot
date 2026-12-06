"""
bot.py — aiogram Telegram bot (admin commands + download alerts + APK via chat)
"""
import logging
import asyncio
import json
import time
from datetime import datetime, timezone
from html import escape
from aiogram import Bot, Dispatcher, Router, F
from aiogram.types import Message, BotCommand, InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery
from aiogram.filters import Command, CommandStart
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.enums import ParseMode
from aiogram.client.default import DefaultBotProperties

import db
from config import BOT_TOKEN, ADMIN_IDS

log = logging.getLogger(__name__)

bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp  = Dispatcher()
router = Router()
dp.include_router(router)


# ── Helpers ────────────────────────────────────────────────────────────────────

def is_admin(msg: Message) -> bool:
    return msg.from_user.id in ADMIN_IDS


async def send_owner_message(telegram_id: int, text: str) -> str:
    try:
        await bot.send_message(telegram_id, text, request_timeout=8)
    except TelegramForbiddenError:
        log.warning("Telegram denied sending to chat %s", telegram_id)
        return "blocked"
    except TelegramBadRequest as error:
        log.warning("Telegram rejected a message to chat %s: %s", telegram_id, error)
        if "chat not found" in str(error).lower():
            return "start_required"
        return "failed"
    except Exception:
        log.exception("Could not send Telegram message to %s", telegram_id)
        return "failed"
    return "sent"


async def send_page_link(telegram_id: int, subdomain: str) -> str:
    return await send_owner_message(telegram_id, f"Your new link is https://{subdomain}.pages.dev")


async def send_download_alert(telegram_id: int, page_title: str, subdomain: str):
    """Send notification to the page owner after a download click."""
    when = datetime.now(timezone.utc).strftime("%d %b %Y, %H:%M UTC")
    await send_owner_message(
        telegram_id,
        f"📥 <b>Download clicked</b>\n"
        f"Page: <b>{escape(page_title or subdomain)}</b>\n"
        f"Site: https://{escape(subdomain)}.pages.dev\n"
        f"Time: {when}",
    )


# ── User commands ──────────────────────────────────────────────────────────────

@router.message(CommandStart())
async def cmd_start(msg: Message):
    user = db.get_or_create_user(msg.from_user.id, msg.from_user.first_name or "")
    active = db.is_user_active(user)

    arguments = (msg.text or "").split(maxsplit=1)
    if active and len(arguments) == 2 and arguments[1].startswith("apk_"):
        page_id = arguments[1].removeprefix("apk_")
        page = next((p for p in db.get_user_pages(msg.from_user.id)
                     if str(p["id"]) == page_id and p["enabled"]), None)
        if page is None:
            await msg.answer("That page is unavailable.")
        else:
            await msg.answer(
                f"Reply to this message with the APK document for "
                f"<b>{escape(page['title'] or page['subdomain'])}</b>.\n"
                f"Page ID: {page['id']}"
            )
        return

    if active:
        pages = db.get_user_pages(msg.from_user.id)
        active_pages = [p for p in pages if p["enabled"]]
        await msg.answer(
            f"👋 Welcome back, <b>{msg.from_user.first_name}</b>!\n\n"
            f"✅ Access active\n"
            f"📄 Pages: {len(active_pages)}/{user['slot_quota']}\n\n"
            f"Use the Mini App to manage your landing pages.",
        )
    else:
        await msg.answer(
            f"👋 Hey <b>{msg.from_user.first_name}</b>!\n\n"
            f"🔑 You need an access key to use this bot.\n"
            f"Use /redeem &lt;key&gt; to activate your account.",
        )


@router.message(Command("redeem"))
async def cmd_redeem(msg: Message):
    parts = msg.text.split(maxsplit=1)
    if len(parts) < 2:
        await msg.answer("Usage: /redeem &lt;your-key&gt;")
        return

    key = parts[1].strip()
    err = db.redeem_key(key, msg.from_user.id, msg.from_user.first_name or "")
    if err:
        await msg.answer(f"❌ {err}")
    else:
        user = db.get_user(msg.from_user.id)
        import datetime
        exp = datetime.datetime.fromtimestamp(user["active_until"]).strftime("%d %b %Y")
        await msg.answer(
            f"✅ <b>Key redeemed!</b>\n\n"
            f"Access valid until: <b>{exp}</b>\n"
            f"Page slots: <b>{user['slot_quota']}</b>\n\n"
            f"Open the Mini App to create your first landing page! 🚀"
        )


@router.message(Command("mypages"))
async def cmd_mypages(msg: Message):
    pages = db.get_user_pages(msg.from_user.id)
    active = [p for p in pages if p["enabled"]]
    if not active:
        await msg.answer("You have no active pages. Use the Mini App to create one.")
        return

    lines = ["📄 <b>Your Pages:</b>\n"]
    for p in active:
        lines.append(
            f"• <b>{p['title']}</b>\n"
            f"  🔗 <code>{p['subdomain']}.pages.dev</code>\n"
            f"  ID: {p['id']}"
        )
    await msg.answer("\n".join(lines))


# ── Admin commands ─────────────────────────────────────────────────────────────

@router.message(Command("genkey"))
async def cmd_genkey(msg: Message):
    if not is_admin(msg):
        return

    # /genkey <days> <slots> <uses>
    # e.g. /genkey 30 2 1
    parts = msg.text.split()
    try:
        days  = int(parts[1]) if len(parts) > 1 else 30
        slots = int(parts[2]) if len(parts) > 2 else 2
        uses  = int(parts[3]) if len(parts) > 3 else 1
    except (ValueError, IndexError):
        await msg.answer("Usage: /genkey &lt;days&gt; &lt;slots&gt; &lt;uses&gt;")
        return

    key = db.create_access_key(days, slots, uses)
    await msg.answer(
        f"🔑 <b>New Access Key</b>\n\n"
        f"<code>{key}</code>\n\n"
        f"Duration: {days} days | Slots: {slots} | Uses: {uses}"
    )


@router.message(Command("stats"))
async def cmd_stats(msg: Message):
    if not is_admin(msg):
        return

    conn = db.get_conn()
    total_users = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    active_users = conn.execute(
        "SELECT COUNT(*) FROM users WHERE active_until > strftime('%s','now')"
    ).fetchone()[0]
    total_pages = conn.execute(
        "SELECT COUNT(*) FROM pages WHERE enabled=1"
    ).fetchone()[0]
    conn.close()

    await msg.answer(
        f"📊 <b>Stats</b>\n\n"
        f"👥 Total users: <b>{total_users}</b>\n"
        f"✅ Active users: <b>{active_users}</b>\n"
        f"📄 Active pages: <b>{total_pages}</b>"
    )


@router.message(Command("suspend"))
async def cmd_suspend(msg: Message):
    if not is_admin(msg):
        return
    parts = msg.text.split()
    if len(parts) < 2:
        await msg.answer("Usage: /suspend &lt;telegram_id&gt;")
        return
    tid = int(parts[1])
    conn = db.get_conn()
    conn.execute("UPDATE users SET suspended=1 WHERE telegram_id=?", (tid,))
    conn.commit()
    conn.close()
    await msg.answer(f"✅ User {tid} suspended.")


@router.message(Command("unsuspend"))
async def cmd_unsuspend(msg: Message):
    if not is_admin(msg):
        return
    parts = msg.text.split()
    if len(parts) < 2:
        await msg.answer("Usage: /unsuspend &lt;telegram_id&gt;")
        return
    tid = int(parts[1])
    conn = db.get_conn()
    conn.execute("UPDATE users SET suspended=0 WHERE telegram_id=?", (tid,))
    conn.commit()
    conn.close()
    await msg.answer(f"✅ User {tid} unsuspended.")


# ── APK via chat ──────────────────────────────────────────────────────────────

@router.message(F.document)
async def handle_document(msg: Message):
    """User sends an APK file directly in chat → upload to GH → update/create page."""
    doc = msg.document
    if not doc or not (doc.file_name or "").lower().endswith(".apk"):
        return  # ignore non-APK documents

    tg_id = msg.from_user.id
    user = db.get_or_create_user(tg_id, msg.from_user.first_name or "")

    if not db.is_user_active(user):
        await msg.answer("❌ Your account is not active. Use /redeem &lt;key&gt; first.")
        return

    pages = [p for p in db.get_user_pages(tg_id) if p["enabled"]]
    if not pages:
        await msg.answer(
            "⚠️ You have no active pages.\n"
            "Create a page first via the Mini App, then send the APK here to update it."
        )
        return

    reply = msg.reply_to_message
    if reply and reply.from_user and reply.from_user.id == bot.id:
        last_line = (reply.text or "").splitlines()[-1:]
        if last_line and last_line[0].startswith("Page ID: "):
            page_id = last_line[0].removeprefix("Page ID: ")
            page = next((p for p in pages if str(p["id"]) == page_id), None)
            if page is None:
                await msg.answer("That page is unavailable.")
                return
            await _apk_upload_and_update(msg, page, doc)
            return

    if len(pages) == 1:
        # Auto-assign to the only page
        await _apk_upload_and_update(msg, pages[0], doc)
    else:
        # Ask user which page
        buttons = [
            [InlineKeyboardButton(
                text=f"📄 {p['title']} ({p['subdomain']})",
                callback_data=f"apk_page:{p['id']}"
            )]
            for p in pages
        ]
        kb = InlineKeyboardMarkup(inline_keyboard=buttons)
        await msg.reply(
            "📱 Which page should this APK update?",
            reply_markup=kb
        )


@router.callback_query(F.data.startswith("apk_page:"))
async def apk_page_callback(cb: CallbackQuery):
    """Callback when user picks a page for APK update."""
    _, page_id_str, *_ = cb.data.split(":", 2)
    page = db.get_page_by_id(int(page_id_str))
    if not page or not page["enabled"]:
        await cb.answer("Page not found.", show_alert=True)
        return

    tg_id = cb.from_user.id
    user = db.get_user(tg_id)
    if not user or not db.is_user_active(user):
        await cb.answer("Your account is inactive.", show_alert=True)
        return
    user_pages = db.get_user_pages(tg_id)
    if not any(p["id"] == int(page_id_str) for p in user_pages):
        await cb.answer("Not your page.", show_alert=True)
        return

    original = getattr(cb.message, "reply_to_message", None)
    doc = original.document if original else None
    if not doc or original.from_user is None or original.from_user.id != tg_id:
        await cb.answer("Send your APK again to update the page.", show_alert=True)
        return

    await cb.answer()
    await _apk_upload_and_update(cb.message, page, doc, tg_id=tg_id)


async def _apk_upload_and_update(msg: Message, page: dict, doc, tg_id: int = None):
    """Download APK, upload to GH releases, redeploy CF page."""
    import cf as cf_module
    import gh as gh_module

    if tg_id is None:
        tg_id = msg.from_user.id

    status_msg = await msg.answer(
        f"⏳ Uploading APK for <b>{escape(page['title'])}</b>...\n"
        f"This may take 30-60 seconds."
    )

    try:
        # Download APK bytes from Telegram
        file = await bot.get_file(doc.file_id)
        apk_bytes = await bot.download_file(file.file_path)
        apk_bytes = apk_bytes.read()

        gh_idx = page["gh_account_idx"]

        # Check if GH configured
        gh_accs = gh_module._gh_accounts()
        if not gh_accs:
            await status_msg.edit_text(
                "❌ GitHub not configured yet.\n"
                "Owner must add GH accounts in Settings."
            )
            return

        # Create GH release + upload APK
        tag = f"release-{int(time.time())}"
        fname = gh_module.apk_asset_filename(doc.file_name)
        rel = await gh_module.gh_create_release(gh_idx, tag, page["title"])
        apk_url = await gh_module.gh_upload_apk(gh_idx, rel["id"], apk_bytes, fname)

        subdomain, _ = await cf_module.cf_deploy_page(
            cf_idx=page["cf_account_idx"],
            title=page["title"],
            apk_url=apk_url,
            page_id=page["id"],
            notify_base_url="https://studio.nemesispanel.shop",
            project_name=page["project_name"],
            template=page["template"],
        )

        conn = db.get_conn()
        try:
            with conn:
                conn.execute(
                    "UPDATE pages SET apk_url=?, apk_mode='github' WHERE id=?",
                    (apk_url, page["id"]),
                )
        finally:
            conn.close()

        db.audit(tg_id, "apk_update_via_chat", f"page_id={page['id']}")

        await status_msg.edit_text(f"✅ APK updated. Your new link is https://{subdomain}.pages.dev")

    except Exception as e:
        logging.exception("APK upload via chat failed")
        await status_msg.edit_text(f"❌ Upload failed: {escape(str(e))}")


async def set_commands():
    await bot.set_my_commands([
        BotCommand(command="start",    description="Start / check status"),
        BotCommand(command="redeem",   description="Redeem access key"),
        BotCommand(command="mypages",  description="List your pages"),
    ])
