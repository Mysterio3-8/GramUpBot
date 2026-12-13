"""Точка входа PR TRON."""
from __future__ import annotations

import asyncio
import logging
from contextlib import suppress

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramAPIError
from aiogram.types import BotCommand, BotCommandScopeAllPrivateChats, BotCommandScopeDefault
from aiogram.fsm.storage.memory import MemoryStorage

from .config import BRAND, CONFIG
from .db import DB
from .handlers import admin, advertise, cabinet, checks, earn, forced_sub, start, support
from .services import subscription_retention

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("PRTron")


async def publish_commands(bot: Bot) -> None:
    """Expose just /start in the menu without removing operational handlers."""
    commands = [BotCommand(command="start", description="Открыть главное меню")]
    for scope in (BotCommandScopeDefault(), BotCommandScopeAllPrivateChats()):
        for language in (None, "ru", "en"):
            try:
                await bot.set_my_commands(commands, scope=scope, language_code=language)
            except TelegramAPIError:
                log.warning("Не удалось обновить меню команд Telegram", exc_info=True)


async def main() -> None:
    if not CONFIG.configured:
        raise SystemExit("BOT_TOKEN не задан. Скопируйте .env.example в .env и заполните.")

    await DB.init()
    granted = await DB.grant_to_all("start", CONFIG.start_bonus)
    if granted:
        log.info("Стартовый бонус %s %s начислен %s пользователям", CONFIG.start_bonus, BRAND.currency, granted)

    bot = Bot(
        token=CONFIG.token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML, protect_content=False),
    )
    dp = Dispatcher(storage=MemoryStorage())

    # admin первым: у него свои команды
    dp.include_router(admin.router)
    # ОП раньше start: в группах /start открывает панель администратора
    dp.include_router(forced_sub.router)
    dp.include_router(start.router)
    dp.include_router(earn.router)
    dp.include_router(subscription_retention.router)
    dp.include_router(advertise.router)
    dp.include_router(cabinet.router)
    dp.include_router(checks.router)
    dp.include_router(support.router)

    me = await bot.me()
    log.info("Запущен @%s (%s) · валюта %s", me.username, BRAND.name, BRAND.currency)
    await publish_commands(bot)
    await bot.delete_webhook(drop_pending_updates=False)
    worker = asyncio.create_task(subscription_retention.run_worker(bot))
    try:
        await dp.start_polling(bot)
    finally:
        worker.cancel()
        with suppress(asyncio.CancelledError):
            await worker


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        pass
