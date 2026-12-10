"""Отдельный бот поддержки @PRTronHelpBot.

Пользователь пишет обращение — оно уходит всем ADMIN_IDS.
Админ отвечает реплаем на это сообщение — ответ возвращается пользователю.
"""
from __future__ import annotations

import asyncio
import html
import logging

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    BotCommand,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from .config import BRAND, CONFIG
from .db import DB
from . import texts as T

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("PRTronHelp")

router = Router()


class HelpState(StatesGroup):
    text = State()


def menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✍️ Написать в поддержку", callback_data="support:write")],
            [InlineKeyboardButton(text="🚀 Основной бот", url=f"https://t.me/{CONFIG.username}")],
            [InlineKeyboardButton(text="📰 Новости", url=BRAND.news_link)],
        ]
    )


@router.message(Command("start", "help", "support"))
async def cmd_start(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(
        T.SUPPORT_BOT_INTRO.format(username=CONFIG.username, news=BRAND.news_link),
        reply_markup=menu(),
    )


@router.callback_query(F.data == "support:write")
async def cb_write(call: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(HelpState.text)
    await call.message.answer(T.SUPPORT_INTRO)
    await call.answer()


@router.message(HelpState.text)
async def process_help(message: Message, state: FSMContext, bot: Bot) -> None:
    text = (message.text or "").strip()
    if not text:
        await message.answer("Пришлите текстовое сообщение.")
        return
    await state.clear()
    delivered = await _forward_to_admins(message, bot)
    await message.answer(T.SUPPORT_SENT if delivered else T.SUPPORT_FAIL)


async def _forward_to_admins(message: Message, bot: Bot) -> int:
    text = (message.text or "").strip()
    if not text:
        return 0
    user = message.from_user
    who = f"@{user.username}" if user.username else (user.full_name or str(user.id))
    await DB.support_log_add(user.id, "in", text)
    body = (
        f"💬 <b>Обращение в поддержку {BRAND.name}</b>\n\n"
        f"👤 {html.escape(who)} · <code>{user.id}</code>\n\n"
        f"{html.escape(text)}\n\n"
        f"<i>Ответьте реплаем на это сообщение — ответ уйдёт пользователю.</i>"
    )
    delivered = 0
    for admin_id in CONFIG.admin_ids:
        try:
            sent = await bot.send_message(admin_id, body)
            await DB.save_support_msg(admin_id, sent.message_id, user.id)
            delivered += 1
        except Exception:  # noqa: BLE001
            log.warning("support message to %s failed", admin_id)
    return delivered


@router.message(F.reply_to_message & F.from_user.id.in_(list(CONFIG.admin_ids)))
async def admin_reply(message: Message, bot: Bot) -> None:
    reply = message.reply_to_message
    if reply is None:
        return
    user_id = await DB.support_user(message.from_user.id, reply.message_id)
    if not user_id:
        return
    body = (message.text or message.caption or "").strip()
    if not body:
        await message.answer("Пришлите текстовый ответ.")
        return
    try:
        await bot.send_message(
            user_id,
            f"💬 <b>Ответ поддержки {BRAND.name}</b>\n\n{html.escape(body)}",
        )
        await DB.support_log_add(user_id, "out", body, message.from_user.id)
        await message.answer("✅ Ответ отправлен пользователю.")
    except Exception:  # noqa: BLE001
        await message.answer("⚠️ Не удалось отправить: пользователь заблокировал бота.")


@router.message(F.text & ~F.text.startswith("/") & ~F.from_user.id.in_(list(CONFIG.admin_ids)))
async def any_text(message: Message, bot: Bot) -> None:
    """Любой текст без команды — сразу обращение в поддержку."""
    delivered = await _forward_to_admins(message, bot)
    await message.answer(T.SUPPORT_SENT if delivered else T.SUPPORT_FAIL)


async def main() -> None:
    if not CONFIG.help_token:
        raise SystemExit("HELP_BOT_TOKEN не задан в .env")

    await DB.init()
    bot = Bot(
        token=CONFIG.help_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(router)

    await bot.set_my_commands([BotCommand(command="start", description="Написать в поддержку")])
    me = await bot.me()
    log.info("Запущен @%s (%s)", me.username, BRAND.name)
    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        pass
