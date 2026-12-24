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
        environment="local" if (config.LOCAL_API_ONLY or config.LOCAL_POLLING) else "production",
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


_reaper_task: asyncio.Task | None = None
_sla_task: asyncio.Task | None = None


def get_bot_from_app(app: web.Application) -> Bot | None:
    from bot.api.security import get_app_bot
    return get_app_bot(app)


def build_webhook_path(secret: str | None = None) -> str:
    clean_secret = (config.WEBHOOK_SECRET if secret is None else secret).strip()
    return f"/webhook/{clean_secret}"


def build_webhook_url(base_url: str | None = None, secret: str | None = None) -> str:
    base = (config.WEBHOOK_URL if base_url is None else base_url).strip().rstrip("/")
    return f"{base}{build_webhook_path(secret)}"


async def _pending_order_reaper_loop() -> None:
    """Periodically cancels stale unpaid online orders to release coupons & points."""
    while True:
        try:
            await asyncio.sleep(300)
            if db.is_configured:
                expired = await db.expire_stale_pending_orders(config.PENDING_ONLINE_ORDER_TTL_MINUTES)
                if expired:
                    logger.info("Expired %s stale pending online order(s)", expired)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Pending order reaper iteration failed: %s", exc)


async def _sla_watchdog_loop(bot: Bot) -> None:
    """Alerts ADMIN_CHAT_ID once when new orders wait unaccepted beyond ORDER_SLA_ALERT_MINUTES."""
    while True:
        try:
            await asyncio.sleep(120)
            if not (db.is_configured and config.ADMIN_CHAT_ID):
                continue
            threshold = max(1, int(getattr(config, "ORDER_SLA_ALERT_MINUTES", 10) or 10))
            stale_orders = await db.get_stale_new_orders(threshold)
            for order in stale_orders:
                oid = str(order.get("id") or "")
                try:
                    await bot.send_message(
                        config.ADMIN_CHAT_ID,
                        (
                            f"⏰ <b>SLA Ogohlantirish!</b>\n\n"
                            f"🔖 Buyurtma: <b>#{oid}</b>\n"
                            f"⌛ {threshold} daqiqadan beri <b>Yangi</b> holatda kutilmoqda!\n"
                            f"💰 Summa: <b>{int(order.get('total') or 0):,} so'm</b>"
                        ),
                        parse_mode="HTML",
                    )
                    await db.mark_order_sla_alerted(oid)
                except Exception as exc:
                    logger.warning("SLA watchdog alert failed for order %s: %s", oid, exc)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("SLA watchdog iteration failed: %s", exc)


async def on_startup(bot: Bot) -> None:
    global _reaper_task, _sla_task
    if not config.LOCAL_API_ONLY:
        await setup_chat_menu_button(bot)
    else:
        logger.info("LOCAL_API_ONLY mode: skipped updating Telegram Chat Menu Button.")
    if db.is_configured and _reaper_task is None:
        _reaper_task = asyncio.create_task(_pending_order_reaper_loop())
    if db.is_configured and _sla_task is None:
        _sla_task = asyncio.create_task(_sla_watchdog_loop(bot))

    if config.LOCAL_API_ONLY or config.LOCAL_POLLING:
        logger.info("Local mode: Telegram webhook was left unchanged.")
        return

    secret = config.WEBHOOK_SECRET.strip()
    webhook_url = build_webhook_url(secret=secret)
    await bot.set_webhook(
        url=webhook_url,
        allowed_updates=["message", "callback_query", "web_app_data"],
        secret_token=secret,
        drop_pending_updates=False,
    )
    info = await bot.get_webhook_info()
    if info.url != webhook_url:
        raise RuntimeError(f"Telegram webhook verification mismatch: expected {webhook_url}, got {info.url!r}")
    logger.info(
        "🚀 Webhook verified: url=%s pending_updates=%s last_error=%s",
        info.url,
        getattr(info, "pending_update_count", 0),
        getattr(info, "last_error_message", None),
    )


async def on_shutdown(bot: Bot):
    global _reaper_task, _sla_task
    logger.info("🔻 Shutting down...")
    for task in (_reaper_task, _sla_task):
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
    _reaper_task = None
    _sla_task = None
    await bot.session.close()
    db.shutdown()


async def _check_readiness() -> tuple[dict, int]:
    from bot.fsm_storage import get_active_fsm_mode
    fsm_mode = get_active_fsm_mode()
    checks: dict[str, object] = {
        "database": False,
        "storage_configured": db.storage_client is not None,
        "fsm_mode": fsm_mode,
        "fsm_table_ready": fsm_mode != "postgres",
    }
    if not db.is_configured:
        return {"status": "error", "detail": "database not configured", "checks": checks}, 503
    try:
        if fsm_mode == "postgres":
            rows = await asyncio.wait_for(
                db._query("SELECT 1 AS ok, to_regclass('public.aiogram_fsm_states') AS tbl"),
                timeout=8,
            )
            checks["database"] = True
            checks["fsm_table_ready"] = bool(rows and rows[0].get("tbl"))
            if not checks["fsm_table_ready"]:
                return {"status": "error", "detail": "aiogram_fsm_states table missing", "checks": checks}, 503
        else:
            await asyncio.wait_for(db._query("SELECT 1 AS ok"), timeout=8)
            checks["database"] = True
    except Exception as e:
        logger.error("health check: database unreachable: %s (%s)", type(e).__name__, e)
        return {"status": "error", "detail": "database unreachable", "checks": checks}, 503
    return {"status": "ok", "checks": checks}, 200


async def health(request):
    payload, code = await _check_readiness()
    return web.json_response(payload, status=code)


async def live_health(request):
    return web.json_response({"status": "alive"})


def main():
    if sys.platform != "win32":
        try:
            import uvloop
            uvloop.install()
        except Exception:
            pass

    validate_startup_config(config)

    from bot.fsm_storage import build_fsm_storage
    bot = Bot(token=config.BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher(storage=build_fsm_storage())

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

    app = web.Application(client_max_size=13 * 1024 * 1024)
    from bot.api.security import security_middleware
    from bot.utils.rate_limiter import rate_limit_middleware
    app.middlewares.append(security_middleware)
    app.middlewares.append(rate_limit_middleware)
    app.router.add_get("/health", health)
    app.router.add_get("/ready", health)
    app.router.add_get("/live", live_health)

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

    webhook_path = build_webhook_path()
    handler = SimpleRequestHandler(
        dispatcher=dp,
        bot=bot,
        secret_token=config.WEBHOOK_SECRET.strip(),
    )
    handler.register(app, path=webhook_path)
    if not config.LOCAL_POLLING:
        setup_application(app, dp, bot=bot)
    from bot.api.security import BOT_APP_KEY
    app[BOT_APP_KEY] = bot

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
