"""Поддержка: сообщение пользователя уходит администраторам бота."""
from __future__ import annotations

import html
import logging

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from ..config import BRAND, CONFIG
from ..db import DB
from .. import texts as T

router = Router()
log = logging.getLogger(__name__)


class SupportState(StatesGroup):
    text = State()


@router.message(Command("support"))
async def cmd_support(message: Message, state: FSMContext) -> None:
    await state.set_state(SupportState.text)
    await message.answer(T.SUPPORT_INTRO)


@router.callback_query(F.data == "support:write")
async def cb_support(call: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(SupportState.text)
    await call.message.answer(T.SUPPORT_INTRO)
    await call.answer()


@router.message(SupportState.text)
async def process_support(message: Message, state: FSMContext, bot: Bot) -> None:
    text = (message.text or "").strip()
    if not text:
        await message.answer("Пришлите текстовое сообщение.")
        return
    await state.clear()

    user = message.from_user
    who = f"@{user.username}" if user.username else (user.full_name or str(user.id))
    await DB.support_log_add(user.id, "in", text)
    body = (
        f"💬 <b>Обращение в поддержку {BRAND.name}</b>\n\n"
        f"👤 {html.escape(who)} · <code>{user.id}</code>\n\n"
        f"{html.escape(text)}"
    )
    delivered = 0
    for admin_id in CONFIG.admin_ids:
        try:
            sent = await bot.send_message(admin_id, body)
            await DB.save_support_msg(admin_id, sent.message_id, user.id)
            delivered += 1
        except Exception:  # noqa: BLE001
            log.warning("support message to %s failed", admin_id)
    await message.answer(T.SUPPORT_SENT if delivered else T.SUPPORT_FAIL)


@router.message(F.reply_to_message)
async def admin_reply(message: Message, bot: Bot) -> None:
    """Админ отвечает реплаем на обращение — ответ уходит пользователю."""
    if message.from_user.id not in CONFIG.admin_ids:
        return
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
