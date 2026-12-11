"""Отдельный бот поддержки @PRTronHelpBot.

Сначала отвечает сам по базе частых вопросов. Если ответа нет — передаёт
обращение всем ADMIN_IDS. Админ отвечает реплаем — ответ уходит пользователю.
"""
from __future__ import annotations

import asyncio
import html
import logging
import time

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandStart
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
from .services import faq
from . import texts as T

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("PRTronHelp")

router = Router()


class HelpState(StatesGroup):
    text = State()


def menu() -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text="❓ Частые вопросы", callback_data="help:faq")],
        [InlineKeyboardButton(text="✍️ Написать в поддержку", callback_data="support:write")],
        [InlineKeyboardButton(text="🚀 Основной бот", url=f"https://t.me/{CONFIG.username}")],
        [InlineKeyboardButton(text="📰 Новости", url=BRAND.news_link)],
    ]
    if BRAND.vk_link:
        rows.append([InlineKeyboardButton(text="🔗 PR TRON во ВКонтакте", url=BRAND.vk_link)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def faq_menu() -> InlineKeyboardMarkup:
    buttons = [
        InlineKeyboardButton(text=item.title, callback_data=f"help:topic:{item.id}")
        for item in faq.FAQ
    ]
    rows = [buttons[i : i + 2] for i in range(0, len(buttons), 2)]
    rows.append([InlineKeyboardButton(text="✍️ Мой вопрос другой", callback_data="support:write")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def topic_menu(item_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="👍 Помогло", callback_data=f"help:ok:{item_id}"),
                InlineKeyboardButton(text="👎 Нужен человек", callback_data=f"help:no:{item_id}"),
            ],
            [InlineKeyboardButton(text="⬅️ К вопросам", callback_data="help:faq")],
        ]
    )


def _answer_text(item: faq.FaqItem) -> str:
    body = item.answer.format(
        username=CONFIG.username,
        rate=CONFIG.tron_per_star,
        fee=int(CONFIG.platform_fee_percent),
        bonus=CONFIG.start_bonus,
        news=BRAND.news_link,
    )
    return body + T.HELP_ANSWER_FOOTER


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(
        T.SUPPORT_BOT_INTRO.format(username=CONFIG.username, news=BRAND.news_link),
        reply_markup=menu(),
    )


@router.message(Command("help", "support", "faq"))
async def cmd_help(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(T.HELP_FAQ_HEADER, reply_markup=faq_menu())


@router.callback_query(F.data == "help:faq")
async def cb_faq(call: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    try:
        await call.message.edit_text(T.HELP_FAQ_HEADER, reply_markup=faq_menu())
    except Exception:  # noqa: BLE001
        await call.message.answer(T.HELP_FAQ_HEADER, reply_markup=faq_menu())
    await call.answer()


@router.callback_query(F.data.startswith("help:topic:"))
async def cb_topic(call: CallbackQuery) -> None:
    item = faq.by_id(call.data.split(":", 2)[2])
    if not item:
        await call.answer("Тема не найдена", show_alert=True)
        return
    await call.message.edit_text(_answer_text(item), reply_markup=topic_menu(item.id))
    await call.answer()


@router.callback_query(F.data.startswith("help:ok:"))
async def cb_ok(call: CallbackQuery) -> None:
    await call.answer(T.HELP_THANKS)


@router.callback_query(F.data.startswith("help:no:"))
async def cb_no(call: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(HelpState.text)
    await call.message.answer(T.HELP_ASK_HUMAN)
    await call.answer()


@router.callback_query(F.data == "support:write")
async def cb_write(call: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(HelpState.text)
    await call.message.answer(T.HELP_ASK_HUMAN)
    await call.answer()


@router.message(HelpState.text)
async def process_help(message: Message, state: FSMContext, bot: Bot) -> None:
    text = (message.text or "").strip()
    if text in {"/cancel", "отмена"}:
        await state.clear()
        await message.answer("Отменено.", reply_markup=menu())
        return
    if not text:
        await message.answer("Пришлите текстовое сообщение.")
        return
    await state.clear()
    delivered = await _forward_to_admins(message, bot)
    await message.answer(T.SUPPORT_SENT if delivered else T.SUPPORT_FAIL, reply_markup=menu())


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


_last_escalation: dict[int, float] = {}


@router.message(F.text & ~F.text.startswith("/"))
async def any_text(message: Message, bot: Bot) -> None:
    """Текст: сначала пробуем FAQ, иначе передаём человеку."""
    item = faq.match(message.text or "")
    if item:
        await message.answer(_answer_text(item), reply_markup=topic_menu(item.id))
        return

    user_id = message.from_user.id
    now = time.monotonic()
    if user_id in CONFIG.admin_ids:
        await message.answer(
            "🤖 Совпадений с FAQ нет. Обращения пользователей приходят сюда — "
            "ответьте реплаем.",
            reply_markup=menu(),
        )
        return
    if now - _last_escalation.get(user_id, 0) < 60:
        await message.answer(T.HELP_ALREADY_ESCALATED)
        return
    _last_escalation[user_id] = now
    delivered = await _forward_to_admins(message, bot)
    await message.answer(T.SUPPORT_SENT if delivered else T.SUPPORT_FAIL, reply_markup=menu())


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

    await bot.set_my_commands(
        [
            BotCommand(command="start", description="Поддержка и частые вопросы"),
            BotCommand(command="faq", description="Частые вопросы"),
        ]
    )
    me = await bot.me()
    log.info("Запущен @%s (%s)", me.username, BRAND.name)
    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        pass
