"""Админ-панель: статистика, рассылка, модерация."""
from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import Message

from ..config import BRAND, CONFIG
from ..db import DB

router = Router()
log = logging.getLogger(__name__)


class AdminState(StatesGroup):
    broadcast = State()


def _is_admin(user_id: int) -> bool:
    return user_id in CONFIG.admin_ids


@router.message(Command("admin"))
async def cmd_admin(message: Message) -> None:
    if not _is_admin(message.from_user.id):
        return
    stats = await DB.stats()
    await message.answer(
        "🛠 <b>Админ-панель</b>\n\n"
        f"👥 Пользователей: {stats['users']}\n"
        f"🗂 Заданий: {stats['tasks']}\n"
        f"✅ Выполнений: {stats['done']}\n"
        f"🧾 Чеков: {stats['checks']}\n\n"
        "/broadcast — рассылка\n"
        "/give &lt;id&gt; &lt;сумма&gt; — начислить\n"
        "/ban &lt;id&gt; — бан\n"
        "/unban &lt;id&gt; — разбан",
    )


@router.message(Command("broadcast"))
async def cmd_broadcast(message: Message, state: FSMContext) -> None:
    if not _is_admin(message.from_user.id):
        return
    await state.set_state(AdminState.broadcast)
    await message.answer("Пришлите текст рассылки. /cancel — отмена")


@router.message(AdminState.broadcast)
async def do_broadcast(message: Message, state: FSMContext, bot: Bot) -> None:
    await state.clear()
    ids = await DB.all_user_ids()
    sent = failed = 0
    for uid in ids:
        try:
            await bot.send_message(uid, message.html_text)
            sent += 1
        except Exception:  # noqa: BLE001
            failed += 1
        await asyncio.sleep(0.03)
    await message.answer(f"Рассылка завершена: {sent} доставлено, {failed} ошибок.")


@router.message(Command("give"))
async def cmd_give(message: Message, command) -> None:
    if not _is_admin(message.from_user.id):
        return
    parts = (command.args or "").split()
    if len(parts) != 2 or not parts[0].isdigit() or not parts[1].lstrip("-").isdigit():
        await message.answer("Формат: /give 123456 5000")
        return
    uid, amount = int(parts[0]), int(parts[1])
    await DB.add_balance(uid, amount)
    await message.answer(f"Начислено {amount} {BRAND.currency} пользователю {uid}")


@router.message(Command("ban"))
async def cmd_ban(message: Message, command) -> None:
    if not _is_admin(message.from_user.id) or not (command.args or "").isdigit():
        return
    await DB.set_field(int(command.args), "banned", 1)
    await message.answer("Забанен.")


@router.message(Command("unban"))
async def cmd_unban(message: Message, command) -> None:
    if not _is_admin(message.from_user.id) or not (command.args or "").isdigit():
        return
    await DB.set_field(int(command.args), "banned", 0)
    await message.answer("Разбанен.")
