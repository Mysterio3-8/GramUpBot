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
    body = (
        f"💬 <b>Обращение в поддержку {BRAND.name}</b>\n\n"
        f"👤 {html.escape(who)} · <code>{user.id}</code>\n\n"
        f"{html.escape(text)}"
    )
    delivered = 0
    for admin_id in CONFIG.admin_ids:
        try:
            await bot.send_message(admin_id, body)
            delivered += 1
        except Exception:  # noqa: BLE001
            log.warning("support message to %s failed", admin_id)
    await message.answer(T.SUPPORT_SENT if delivered else T.SUPPORT_FAIL)
