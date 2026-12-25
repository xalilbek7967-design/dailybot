from __future__ import annotations

import asyncio
import logging
import sys

from aiohttp import web
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import BotCommand, BotCommandScopeChat
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application

from bot.config import Config, load_config
from bot.db import Database
from bot.handlers import setup_routers
from bot.middlewares import RegisterUserMiddleware, TimingMiddleware
from bot.scheduler import reminder_loop
from bot.transcription import close_http_session


async def _health_handler(_request: web.Request) -> web.Response:
    return web.Response(text="OK - Bot ishlamoqda")


async def _start_health_server(port: int) -> web.AppRunner:
    app = web.Application()
    app.router.add_get("/", _health_handler)
    app.router.add_get("/health", _health_handler)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, host="0.0.0.0", port=port)
    await site.start()
    logging.info("Healthcheck server 0.0.0.0:%s da ishga tushdi", port)
    return runner


async def _run_webhook(bot: Bot, dp: Dispatcher, config: Config) -> None:
    port = config.port or 8080
    webhook_base = config.webhook_url.rstrip("/")
    webhook_path = "/webhook"
    allowed_updates = dp.resolve_used_update_types()
    await bot.set_webhook(
        url=f"{webhook_base}{webhook_path}",
        secret_token=config.webhook_secret,
        allowed_updates=allowed_updates,
        drop_pending_updates=False,
    )

    app = web.Application()
    app.router.add_get("/", _health_handler)
    app.router.add_get("/health", _health_handler)
    SimpleRequestHandler(
        dispatcher=dp,
        bot=bot,
        secret_token=config.webhook_secret,
        handle_in_background=True,
    ).register(app, path=webhook_path)
    setup_application(app, dp, bot=bot)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, host="0.0.0.0", port=port)
    await site.start()
    logging.info("Webhook server 0.0.0.0:%s da ishga tushdi (%s%s)", port, webhook_base, webhook_path)
    try:
        await asyncio.Event().wait()
    finally:
        await runner.cleanup()


async def run() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )
    config = load_config()
    if not config.bot_token or "ExampleYourTelegramBotToken" in config.bot_token:
        logging.error(
            "BOT_TOKEN topilmadi! .env faylini yarating va @BotFather tokenini yozing (.env.example ga qarang)."
        )
        sys.exit(1)

    db = Database(config.db_path, database_url=config.database_url, schema=config.db_schema)
    await db.init()
    logging.info("Baza: %s", f"PostgreSQL (sxema: {config.db_schema})" if db.is_postgres else f"SQLite ({config.db_path})")

    bot = Bot(
        token=config.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    user_commands = [
        BotCommand(command="start", description="Botni boshlash"),
        BotCommand(command="kirim", description="Kirim qo'shish"),
        BotCommand(command="chiqim", description="Chiqim qo'shish"),
        BotCommand(command="balans", description="Balans va hisobot"),
        BotCommand(command="excel", description="Excel hisobot yuklab olish"),
        BotCommand(command="reja", description="Yangi kunlik reja qo'shish"),
        BotCommand(command="rejalar", description="Kunlik rejalarni ko'rish"),
        BotCommand(command="reset", description="Hammasini 0 dan boshlash"),
        BotCommand(command="help", description="Yordam"),
        BotCommand(command="cancel", description="Amalni bekor qilish"),
    ]
    await bot.set_my_commands(user_commands)
    # Admins additionally see /admin in their command menu (set concurrently)
    if config.admin_ids:
        admin_commands = [*user_commands, BotCommand(command="admin", description="🛠 Admin panel")]
        admin_ids = list(config.admin_ids)
        results = await asyncio.gather(
            *(
                bot.set_my_commands(admin_commands, scope=BotCommandScopeChat(chat_id=admin_id))
                for admin_id in admin_ids
            ),
            return_exceptions=True,
        )
        for admin_id, res in zip(admin_ids, results):
            if isinstance(res, Exception):  # admin has not opened the bot yet
                logging.warning("Admin %s uchun buyruqlar o'rnatilmadi: %s", admin_id, res)
    else:
        logging.warning("ADMIN_IDS bo'sh: admin panel va operator aloqasi o'chiq.")

    dp = Dispatcher()
    dp["db"] = db
    dp["config"] = config
    timing = TimingMiddleware()
    dp.message.outer_middleware(timing)
    dp.callback_query.outer_middleware(timing)
    register_users = RegisterUserMiddleware()
    dp.message.outer_middleware(register_users)
    dp.callback_query.outer_middleware(register_users)
    dp.include_router(setup_routers())

    scheduler_task = asyncio.create_task(reminder_loop(bot, db, config.tz))
    health_runner: web.AppRunner | None = None
    logging.info(
        "Bot ishga tushdi (Timezone: %s, LOG_TIMING=%s, SLOW_LOG_MS=%d, GEMINI_TIMEOUT_S=%.1f/%.1f)",
        config.timezone_name,
        config.log_timing,
        config.slow_log_ms,
        config.gemini_timeout_s,
        config.gemini_total_timeout_s,
    )
    try:
        if config.webhook_url:
            await _run_webhook(bot, dp, config)
        else:
            await bot.delete_webhook(drop_pending_updates=False)
            if config.port:
                health_runner = await _start_health_server(config.port)
            await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        scheduler_task.cancel()
        try:
            await scheduler_task
        except asyncio.CancelledError:
            pass
        if health_runner is not None:
            await health_runner.cleanup()
        await close_http_session()
        await bot.session.close()
        await db.close()


if __name__ == "__main__":
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        pass
