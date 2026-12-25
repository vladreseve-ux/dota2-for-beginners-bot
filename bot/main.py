from __future__ import annotations

import asyncio
import logging
import sys
from typing import Any, Awaitable, Callable, Dict

from aiogram import BaseMiddleware, Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramConflictError, TelegramUnauthorizedError
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import CallbackQuery, Message, TelegramObject

from bot.config import APP_DIR, Settings, load_settings
from bot.handlers import BotServices
from bot.handlers import assistant as assistant_handler
from bot.handlers import common as common_handler
from bot.handlers import photo as photo_handler
from bot.keyboards.main_menu import get_bot_commands
from bot.services.knowledge_base import KnowledgeBase
from bot.services.llm_client import LLMClient
from bot.services.opendota import OpenDotaSyncService
from bot.services.rate_limit import RateLimiter
from bot.services.storage import MatchStorage
from bot.services.vision import VisionService


def configure_console_utf8() -> None:
    """Safely switch stdout/stderr to UTF-8 on Windows so Cyrillic and emoji never crash logging."""
    for stream in (sys.stdout, sys.stderr):
        try:
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def setup_logging() -> None:
    configure_console_utf8()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        stream=sys.stdout,
    )
    # Keep verbose HTTP/SDK loggers quiet so tokens, keys, or base64 payloads never leak
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    logging.getLogger("openai").setLevel(logging.WARNING)
    logging.getLogger("aiogram.event").setLevel(logging.WARNING)


class AccessControlMiddleware(BaseMiddleware):
    """Restrict bot access when ALLOWED_USER_IDS is configured."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any],
    ) -> Any:
        user = getattr(event, "from_user", None)
        if user is not None and not self.settings.is_user_allowed(user.id):
            if isinstance(event, Message):
                await event.answer("⛔ Доступ к этому боту ограничен владельцем.")
            elif isinstance(event, CallbackQuery):
                await event.answer("Доступ ограничен.", show_alert=True)
            return None
        return await handler(event, data)


async def run_bot() -> None:
    setup_logging()
    logger = logging.getLogger("bot.main")
    settings = load_settings()

    if not settings.TELEGRAM_BOT_TOKEN.strip():
        logger.error(
            "TELEGRAM_BOT_TOKEN не задан в %s. Запусти tools\\configure_telegram.bat или заполни .env.",
            settings.env_path,
        )
        raise SystemExit(1)

    logger.info("APP_DIR=%s", APP_DIR)
    logger.info("Starting Dota 2 Beginner Tactical Bot (%s)", settings.safe_summary())

    kb = KnowledgeBase(settings.data_dir)
    logger.info(
        "Loaded KnowledgeBase: %d heroes, %d items, %d neutrals, %d glossary terms.",
        len(kb.heroes),
        len(kb.items),
        len(kb.neutral_items),
        len(kb.glossary),
    )

    storage = MatchStorage(
        db_path=settings.resolved_db_path,
        max_enemies=settings.MAX_CONTEXT_ENEMIES,
    )
    await storage.init()

    llm = LLMClient(
        api_key=settings.LLM_API_KEY,
        base_url=settings.LLM_BASE_URL,
        model=settings.LLM_MODEL,
        timeout_seconds=settings.LLM_TIMEOUT_SECONDS,
    )
    vision = VisionService(
        api_key=settings.effective_vision_api_key,
        base_url=settings.effective_vision_base_url,
        model=settings.effective_vision_model,
        enabled=settings.ENABLE_VISION,
        timeout_seconds=settings.VISION_TIMEOUT_SECONDS,
    )
    opendota = OpenDotaSyncService(
        cache_dir=settings.cache_dir,
        sync_interval_hours=settings.OPENDOTA_SYNC_INTERVAL_HOURS,
        enable_sync=settings.ENABLE_OPENDOTA_SYNC,
        enable_popularity=settings.ENABLE_OPENDOTA_POPULARITY,
        enable_matchups=settings.ENABLE_OPENDOTA_MATCHUPS,
        on_sync_complete=kb.reload_opendota_cache,
    )
    rate_limiter = RateLimiter(
        text_cooldown=settings.RATE_LIMIT_SECONDS,
        photo_cooldown=settings.PHOTO_RATE_LIMIT_SECONDS,
    )

    services = BotServices(
        settings=settings,
        kb=kb,
        storage=storage,
        llm=llm,
        vision=vision,
        opendota=opendota,
        rate_limiter=rate_limiter,
    )

    bot = Bot(
        token=settings.TELEGRAM_BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher(storage=MemoryStorage())
    dp["services"] = services

    access_mw = AccessControlMiddleware(settings)
    dp.message.middleware(access_mw)
    dp.callback_query.middleware(access_mw)

    # Order matters: specific commands and photo handlers before free-text catch-all
    dp.include_router(common_handler.router)
    dp.include_router(photo_handler.router)
    dp.include_router(assistant_handler.router)

    if settings.AUTO_SET_TELEGRAM_MENU:
        try:
            await bot.set_my_commands(get_bot_commands())
            logger.info("Telegram command menu synced (%d commands).", len(get_bot_commands()))
        except Exception as exc:
            logger.warning("Could not sync Telegram command menu on startup: %s", type(exc).__name__)

    await opendota.start()
    try:
        logger.info("Polling started. Нажми Ctrl+C для остановки.")
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    except TelegramConflictError:
        logger.error(
            "ОШИБКА: Уже запущена другая копия этого бота с тем же TELEGRAM_BOT_TOKEN! "
            "Закрой второе окно бота (или контейнер/сервер) и перезапусти."
        )
        raise SystemExit(1)
    except TelegramUnauthorizedError:
        logger.error(
            "ОШИБКА 401: Telegram отклонил TELEGRAM_BOT_TOKEN. "
            "Проверь токен в .env или обнови его через tools\\configure_telegram.bat."
        )
        raise SystemExit(1)
    finally:
        logger.info("Shutting down gracefully...")
        await opendota.stop()
        await llm.close()
        await vision.close()
        await storage.close()
        await bot.session.close()
        logger.info("Shutdown complete.")


def main() -> None:
    try:
        asyncio.run(run_bot())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
