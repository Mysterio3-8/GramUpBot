"""ОП — обязательная подписка (force subscribe) для групп и каналов."""
from __future__ import annotations

import logging

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import (
    CallbackQuery,
    ChatMemberUpdated,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from ..db import DB
from ..keyboards import forced_sub_menu
from .. import texts as T
from ..services.media import answer_card
from ..services.tasks import is_subscribed

router = Router()
log = logging.getLogger(__name__)


@router.message(F.text == "🔐 ОП (Проверка подписки)")
async def txt_force_sub(message: Message) -> None:
    await answer_card(message, "09_subscription", T.FORCED_SUB_INTRO, reply_markup=forced_sub_menu())


@router.callback_query(F.data == "fs:manage")
async def cb_manage(call: CallbackQuery) -> None:
    rows = await DB.list_force_subs(call.from_user.id)
    if not rows:
        await answer_card(
            call.message,
            "12_empty",
            "У вас пока нет групп с проверкой подписки.\n\n"
            "Добавьте бота в группу кнопкой «Добавить бота» — и он появится здесь.",
        )
        await call.answer()
        return
    for row in rows:
        channels = [c for c in (row["channels"] or "").split(",") if c]
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="➕ Добавить канал", callback_data=f"fs:add:{row['chat_id']}")],
                [InlineKeyboardButton(text="➖ Убрать канал", callback_data=f"fs:del:{row['chat_id']}")],
                [InlineKeyboardButton(text="📋 Список", callback_data=f"fs:list:{row['chat_id']}")],
            ]
        )
        await call.message.answer(
            f"👥 <b>{row['chat_title'] or row['chat_id']}</b>\n"
            f"Каналов в проверке: {len(channels)}",
            reply_markup=kb,
        )
    await call.answer()


@router.callback_query(F.data.startswith("fs:list:"))
async def cb_list(call: CallbackQuery) -> None:
    chat_id = int(call.data.split(":")[2])
    row = await DB.get_force_sub(call.from_user.id, chat_id)
    channels = [c for c in ((row["channels"] if row else "") or "").split(",") if c]
    await call.message.answer(
        "📋 Каналы в проверке:\n" + ("\n".join(f"• {c}" for c in channels) if channels else "пока пусто")
    )
    await call.answer()


@router.callback_query(F.data.startswith("fs:add:"))
async def cb_add_hint(call: CallbackQuery) -> None:
    chat_id = int(call.data.split(":")[2])
    await call.message.answer(
        f"Отправьте в группе команду:\n<code>/setsub @канал</code>\n\n"
        f"Или добавьте вручную здесь: <code>/setsub {chat_id} @канал</code> (для админов бота)"
    )
    await call.answer()


@router.callback_query(F.data.startswith("fs:del:"))
async def cb_del_hint(call: CallbackQuery) -> None:
    await call.message.answer("Удалить канал: команда <code>/delsub @канал</code> в группе.")
    await call.answer()


@router.callback_query(F.data == "fs:commands")
async def cb_commands(call: CallbackQuery) -> None:
    await call.message.answer(
        "⌨️ <b>Команды для админов группы</b>\n\n"
        "/setsub @канал — добавить канал в проверку\n"
        "/delsub @канал — убрать канал\n"
        "/subs — список каналов\n"
        "/checksub — проверить подписку у себя"
    )
    await call.answer()


@router.my_chat_member()
async def on_bot_added(event: ChatMemberUpdated) -> None:
    if event.chat.type not in {"group", "supergroup"}:
        return
    new_status = event.new_chat_member.status
    if new_status in {"administrator", "member"}:
        await DB.upsert_force_sub(event.from_user.id, event.chat.id, event.chat.title or "")


@router.message(Command("setsub"))
async def cmd_setsub(message: Message, command: CommandObject) -> None:
    if message.chat.type not in {"group", "supergroup"}:
        await message.answer("Команда работает только в группе.")
        return
    target = (command.args or "").strip()
    if not target:
        await message.answer("Формат: /setsub @канал")
        return
    username = target if target.startswith("@") else f"@{target.lstrip('@')}"
    row = await DB.get_force_sub(message.from_user.id, message.chat.id)
    if not row:
        # владельцем считаем первого админа, добавившего бота
        await DB.upsert_force_sub(message.from_user.id, message.chat.id, message.chat.title or "")
        row = await DB.get_force_sub(message.from_user.id, message.chat.id)
    channels = [c for c in ((row["channels"] if row else "") or "").split(",") if c]
    if username in channels:
        await message.answer("Уже в списке.")
        return
    channels.append(username)
    await DB.set_force_channels(message.from_user.id, message.chat.id, ",".join(channels))
    await message.answer(f"✅ Канал {username} добавлен в проверку подписки.")


@router.message(Command("delsub"))
async def cmd_delsub(message: Message, command: CommandObject) -> None:
    target = (command.args or "").strip()
    username = target if target.startswith("@") else f"@{target.lstrip('@')}"
    row = await DB.get_force_sub(message.from_user.id, message.chat.id)
    if not row:
        await message.answer("Проверка не настроена.")
        return
    channels = [c for c in row["channels"].split(",") if c and c != username]
    await DB.set_force_channels(message.from_user.id, message.chat.id, ",".join(channels))
    await message.answer(f"➖ {username} убран из проверки.")


@router.message(Command("subs"))
async def cmd_subs(message: Message) -> None:
    row = await DB.get_force_sub(message.from_user.id, message.chat.id)
    channels = [c for c in ((row["channels"] if row else "") or "").split(",") if c]
    await message.answer("📋 " + (", ".join(channels) if channels else "список пуст"))


@router.message(Command("checksub"))
async def cmd_checksub(message: Message, bot: Bot) -> None:
    ok = await _check_user(bot, message.from_user.id, message.chat.id)
    await message.answer("✅ Подписка подтверждена" if ok else "❌ Вы не подписаны на все каналы")


async def _check_user(bot: Bot, owner_id: int, chat_id: int) -> bool:
    row = await DB.get_force_sub(owner_id, chat_id)
    if not row:
        return True
    for channel in [c for c in (row["channels"] or "").split(",") if c]:
        try:
            chat = await bot.get_chat(channel)
        except Exception:  # noqa: BLE001
            continue
        status = await is_subscribed(bot, chat.id, user_id=owner_id)
        if not status:
            return False
    return True
