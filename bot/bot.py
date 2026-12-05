import asyncio
import logging
import os
import sys
from aiohttp import web
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import ErrorEvent
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application
import sentry_sdk

from bot.api import admin_api  # noqa: F401
from bot.api import payments_api  # noqa: F401
from bot.api import promo_api  # noqa: F401
from bot.api import web_api  # noqa: F401
from bot.api.router import MAX_RECEIPT_UPLOAD_BYTES, routes, setup_cors
from bot.config import config, validate_startup_config
from bot.database import db
from bot.handlers import admin, courier, customer, menu_wizard
from bot.middlewares.auth import AuthMiddleware
from bot.middlewares.i18n import I18nMiddleware
from bot.middlewares.license import LicenseCheckMiddleware
from bot.middlewares.throttle import ThrottleMiddleware

sentry_dsn = getattr(config, "SENTRY_DSN", None) or os.getenv("SENTRY_DSN")
if sentry_dsn:
    sentry_sdk.init(
        dsn=sentry_dsn,
        traces_sample_rate=0.2,
        send_default_pii=False,
    )

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)


async def setup_chat_menu_button(bot: Bot) -> None:
    if config.MINI_APP_URL and config.MINI_APP_URL.startswith("https://"):
        try:
            from aiogram.types import MenuButtonWebApp, WebAppInfo
            await bot.set_chat_menu_button(
                menu_button=MenuButtonWebApp(
                    text="🍽 Menyu",
                    web_app=WebAppInfo(url=config.MINI_APP_URL),
                )
            )
            logger.info("Telegram Chat Menu Button configured: %s", config.MINI_APP_URL)
        except Exception as e:
            logger.warning("Failed to configure chat menu button: %s", e)


async def on_startup(bot: Bot) -> None:
    await setup_chat_menu_button(bot)
    if config.LOCAL_API_ONLY or config.LOCAL_POLLING:
        logger.info("Local mode: Telegram webhook was left unchanged.")
        return

    webhook_url = f"{config.WEBHOOK_URL}/webhook/{config.WEBHOOK_SECRET}"
    await bot.delete_webhook(drop_pending_updates=True)
    await bot.set_webhook(
        url=webhook_url,
        allowed_updates=["message", "callback_query", "web_app_data"],
        secret_token=config.WEBHOOK_SECRET,
    )
    logger.info(f"🚀 Webhook set to: {webhook_url}")


async def on_shutdown(bot: Bot):
    logger.info("🔻 Shutting down...")
    await bot.session.close()
    db.shutdown()


async def health(request):
    if db.client is None:
        return web.json_response({"status": "error", "detail": "database not configured"}, status=503)
    try:
        await asyncio.wait_for(
            db._run_sync(lambda: db.client.table("categories").select("id").limit(1).execute()),
            timeout=5,
        )
    except Exception as e:
        logger.error(f"health check: database unreachable: {e}")
        return web.json_response({"status": "error", "detail": "database unreachable"}, status=503)
    return web.json_response({"status": "ok"})


def main():
    if sys.platform != "win32":
        try:
            import uvloop
            uvloop.install()
        except Exception:
            pass

    validate_startup_config(config)

    from aiogram.fsm.storage.memory import MemoryStorage
    bot = Bot(token=config.BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher(storage=MemoryStorage())

    # Register Middlewares on both messages and callback queries
    throttle_mw = ThrottleMiddleware()
    auth_mw = AuthMiddleware()
    i18n_mw = I18nMiddleware()

    dp.update.outer_middleware(LicenseCheckMiddleware(cache_timeout=120))
    dp.message.outer_middleware(throttle_mw)
    dp.callback_query.outer_middleware(throttle_mw)
    dp.message.outer_middleware(auth_mw)
    dp.callback_query.outer_middleware(auth_mw)
    dp.message.outer_middleware(i18n_mw)
    dp.callback_query.outer_middleware(i18n_mw)

    # Register Routers (Admin first to catch /admin)
    dp.include_router(admin.router)
    dp.include_router(courier.router)
    dp.include_router(customer.router)
    dp.include_router(menu_wizard.router)

    @dp.errors()
    async def global_error_handler(event: ErrorEvent):
        logger.exception("Global exception handled: %s", event.exception)

    dp.startup.register(on_startup)
    dp.shutdown.register(on_shutdown)

    app = web.Application(client_max_size=MAX_RECEIPT_UPLOAD_BYTES + 1024 * 1024)
    from bot.api.security import security_middleware
    from bot.utils.rate_limiter import rate_limit_middleware
    app.middlewares.append(security_middleware)
    app.middlewares.append(rate_limit_middleware)
    app.router.add_get("/health", health)

    app.add_routes(routes)

    # Serve static Mini App if dist exists
    dist_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "miniapp-react", "dist")
    if os.path.isdir(dist_dir):
        async def serve_index(request):
            return web.FileResponse(os.path.join(dist_dir, "index.html"))

        async def serve_admin(request):
            return web.FileResponse(os.path.join(dist_dir, "admin.html"))

        app.router.add_get("/", serve_index)
        app.router.add_get("/index.html", serve_index)
        app.router.add_get("/admin.html", serve_admin)
        if os.path.isdir(os.path.join(dist_dir, "assets")):
            app.router.add_static("/assets", os.path.join(dist_dir, "assets"))
        if os.path.isdir(os.path.join(dist_dir, "images")):
            app.router.add_static("/images", os.path.join(dist_dir, "images"))

    setup_cors(app)

    webhook_path = f"/webhook/{config.WEBHOOK_SECRET}"
    handler = SimpleRequestHandler(
        dispatcher=dp,
        bot=bot,
        secret_token=config.WEBHOOK_SECRET,
    )
    handler.register(app, path=webhook_path)
    if not config.LOCAL_POLLING:
        setup_application(app, dp, bot=bot)
    app["bot"] = bot

    if config.LOCAL_POLLING:
        async def run_local() -> None:
            runner = web.AppRunner(app)
            await runner.setup()
            site = web.TCPSite(runner, host="0.0.0.0", port=config.PORT, backlog=2048)
            await site.start()
            logger.info("Local API server started; Telegram bot is polling for updates.")
            try:
                await setup_chat_menu_button(bot)
                await dp.start_polling(bot)
            finally:
                await runner.cleanup()
                await on_shutdown(bot)

        asyncio.run(run_local())
        return

    logger.info(f"✨ Starting server on port {config.PORT}")
    web.run_app(app, host="0.0.0.0", port=config.PORT, backlog=2048)


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as e:
        logger.critical(str(e))
        raise SystemExit(1)
