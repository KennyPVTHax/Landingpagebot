"""
main.py — entry point: starts aiohttp API + aiogram bot together
"""
import asyncio
import logging
import sys
from aiohttp import web
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application

import db
from bot import bot, dp, set_commands
from api import make_app
from config import WEBHOOK_HOST, WEBHOOK_PORT, WEBHOOK_SECRET, API_PORT

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
log = logging.getLogger(__name__)


async def on_startup(app: web.Application):
    db.init_db()
    log.info("DB initialised.")

    if WEBHOOK_HOST:
        webhook_url = f"{WEBHOOK_HOST.rstrip('/')}/webhook/bot"
        await bot.set_webhook(
            url=webhook_url,
            secret_token=WEBHOOK_SECRET or None,
            drop_pending_updates=True,
        )
        log.info("Webhook set: %s", webhook_url)
    else:
        # polling fallback (dev mode)
        asyncio.create_task(dp.start_polling(bot, handle_signals=False))
        log.info("Bot started in polling mode.")

    await set_commands()
    log.info("Bot commands registered.")


async def on_shutdown(app: web.Application):
    await bot.session.close()
    log.info("Bot session closed.")


def main():
    db.init_db()
    app = make_app()
    app.on_startup.append(on_startup)
    app.on_shutdown.append(on_shutdown)

    if WEBHOOK_HOST:
        # Register webhook handler on the same aiohttp app
        SimpleRequestHandler(
            dispatcher=dp,
            bot=bot,
            secret_token=WEBHOOK_SECRET or None,
        ).register(app, path="/webhook/bot")
        setup_application(app, dp, bot=bot)

    log.info("Starting server on 0.0.0.0:%d", API_PORT)
    web.run_app(app, host="0.0.0.0", port=API_PORT)


if __name__ == "__main__":
    main()
