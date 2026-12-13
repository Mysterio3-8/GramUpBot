"""ОП — обязательная подписка (force subscribe) для групп и каналов."""
from __future__ import annotations

import asyncio
import logging
import re
import time

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    ChatMemberUpdated,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from ..config import CONFIG
from ..db import DB
from ..keyboards import (
    LANG_NAMES,
    forced_sub_menu,
    fs_autodel_menu,
    fs_back_settings,
    fs_settings_menu,
    fs_toggle_menu,
    group_panel_back,
    group_panel_menu,
    language_menu,
)
from .. import texts as T
from ..services.media import answer_card
from ..services.tasks import is_subscribed

router = Router()
log = logging.getLogger(__name__)

GROUP_TYPES = {"group", "supergroup"}


class ForceSubState(StatesGroup):
    add_channel = State()


def _channels(row) -> list[str]:
    return [c for c in ((row["channels"] if row else "") or "").split(",") if c]


def _parse_target(text: str) -> str | None:
    """@username из @name, name или https://t.me/name."""
    value = (text or "").strip()
    if "t.me/" in value:
        value = value.split("t.me/", 1)[1]
        value = value.split("/", 1)[0].split("?", 1)[0]
    value = value.lstrip("@")
    if not re.fullmatch(r"[A-Za-z0-9_]{4,64}", value):
        return None
    return "@" + value


_admin_cache: dict[tuple[int, int], tuple[bool, float]] = {}
ADMIN_CACHE_TTL = 300


async def _is_admin(bot: Bot, chat_id: int, user_id: int) -> bool:
    key = (chat_id, user_id)
    cached = _admin_cache.get(key)
    now = time.monotonic()
    if cached and now - cached[1] < ADMIN_CACHE_TTL:
        return cached[0]
    try:
        member = await bot.get_chat_member(chat_id, user_id)
        result = member.status in {"creator", "administrator"}
    except Exception:  # noqa: BLE001
        result = False
    _admin_cache[key] = (result, now)
    return result


async def _admin_groups(bot: Bot, user_id: int) -> list[tuple[int, str]]:
    groups: list[tuple[int, str]] = []
    for row in await DB.all_force_subs():
        chat_id = int(row["chat_id"])
        if await _is_admin(bot, chat_id, user_id):
            groups.append((chat_id, row["chat_title"] or str(chat_id)))
    return groups


async def _send_private_menu(message: Message, user_id: int, bot: Bot) -> None:
    groups = await _admin_groups(bot, user_id)
    text = T.FORCED_SUB_INTRO
    if not groups:
        text += "\n\n" + T.FORCED_SUB_EMPTY
    await answer_card(message, "09_subscription", text, reply_markup=forced_sub_menu(groups))


def _panel_text(chat) -> str:
    title = chat.title or "Группа"
    return f"{T.GROUP_PANEL_TEXT}\n\n👥 <b>{title}</b>"


async def _ensure_group(message: Message) -> None:
    row = await DB.get_force_sub_by_chat(message.chat.id)
    if not row:
        await DB.upsert_force_sub(
            message.from_user.id if message.from_user else 0,
            message.chat.id,
            message.chat.title or "",
        )


@router.message(F.text == "🔐 ОП (Проверка подписки)", F.chat.type == "private")
async def txt_force_sub(message: Message, bot: Bot) -> None:
    await _send_private_menu(message, message.from_user.id, bot)


@router.callback_query(F.data == "fs:manage")
async def cb_manage(call: CallbackQuery, bot: Bot) -> None:
    await _send_private_menu(call.message, call.from_user.id, bot)
    await call.answer()


@router.callback_query(F.data.startswith("fs:group:"))
async def cb_group(call: CallbackQuery, bot: Bot) -> None:
    chat_id = int(call.data.split(":")[2])
    if not await _is_admin(bot, chat_id, call.from_user.id):
        await call.answer("Вы не администратор этой группы.", show_alert=True)
        return
    row = await DB.get_force_sub_by_chat(chat_id)
    channels = _channels(row)
    title = row["chat_title"] if row else str(chat_id)
    text = f"👥 <b>{title}</b>\n\n"
    if channels:
        text += "Проверяемые каналы:\n" + "\n".join(f"• {c}" for c in channels)
    else:
        text += "Проверка подписки пока не настроена."
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="➕ Добавить проверку подписки", callback_data=f"fs:addchannel:{chat_id}")],
            [InlineKeyboardButton(text="📋 Активные ОП", callback_data="fs:active")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="fs:manage")],
        ]
    )
    await call.message.answer(text, reply_markup=kb)
    await call.answer()


# ---------- панель группы ----------


@router.message(CommandStart(), F.chat.type.in_(GROUP_TYPES))
async def cmd_start_group(message: Message, bot: Bot) -> None:
    if not message.from_user or not await _is_admin(bot, message.chat.id, message.from_user.id):
        return
    await _ensure_group(message)
    await message.answer(_panel_text(message.chat), reply_markup=group_panel_menu())


@router.message(Command("reload"), F.chat.type.in_(GROUP_TYPES))
async def cmd_reload(message: Message, bot: Bot) -> None:
    if not message.from_user or not await _is_admin(bot, message.chat.id, message.from_user.id):
        await message.answer("Команда доступна только администраторам группы.")
        return
    await _ensure_group(message)
    count = await _refresh_admins(bot, message.chat.id)
    await message.answer(f"✅ Кэш админов обновлён: {count}")


async def _refresh_admins(bot: Bot, chat_id: int) -> int:
    for key in [k for k in _admin_cache if k[0] == chat_id]:
        _admin_cache.pop(key, None)
    try:
        admins = await bot.get_chat_administrators(chat_id)
        for admin in admins:
            _admin_cache[(chat_id, admin.user.id)] = (
                admin.status in {"creator", "administrator"},
                time.monotonic(),
            )
        return len([a for a in admins if not a.user.is_bot])
    except Exception:  # noqa: BLE001
        return 0


@router.callback_query(F.data == "fs:panel")
async def cb_panel(call: CallbackQuery) -> None:
    try:
        await call.message.edit_text(_panel_text(call.message.chat), reply_markup=group_panel_menu())
    except Exception:  # noqa: BLE001
        await call.message.answer(_panel_text(call.message.chat), reply_markup=group_panel_menu())
    await call.answer()


@router.callback_query(F.data == "fs:langmenu")
async def cb_langmenu(call: CallbackQuery) -> None:
    try:
        await call.message.edit_text("🌐 Выберите язык чата:", reply_markup=language_menu())
    except Exception:  # noqa: BLE001
        await call.message.answer("🌐 Выберите язык чата:", reply_markup=language_menu())
    await call.answer()


@router.callback_query(F.data.startswith("fs:lang:"))
async def cb_lang(call: CallbackQuery) -> None:
    code = call.data.split(":")[2]
    label = LANG_NAMES.get(code)
    if not label:
        await call.answer("Неизвестный язык", show_alert=True)
        return
    if call.message.chat.type in GROUP_TYPES:
        await DB.set_chat_lang(call.message.chat.id, code)
        text = f"✅ Язык чата: {label}"
        try:
            await call.message.edit_text(text, reply_markup=group_panel_back())
        except Exception:  # noqa: BLE001
            await call.message.answer(text, reply_markup=group_panel_back())
    await call.answer()


@router.callback_query(F.data.startswith("fs:addchannel"))
async def cb_addchannel(call: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    parts = call.data.split(":")
    chat_id = int(parts[2]) if len(parts) > 2 else call.message.chat.id
    if not await _is_admin(bot, chat_id, call.from_user.id):
        await call.answer("Вы не администратор этой группы.", show_alert=True)
        return
    await state.set_state(ForceSubState.add_channel)
    await state.update_data(fs_chat=chat_id)
    await call.message.answer(
        "Пришлите @username канала, группы или бота, на который нужно проверить подписку.\n\n"
    )
    await call.answer()


@router.callback_query(F.data == "fs:active")
async def cb_active(call: CallbackQuery) -> None:
    row = await DB.get_force_sub_by_chat(call.message.chat.id) if call.message.chat.type in GROUP_TYPES else None
    channels = _channels(row)
    text = "📋 <b>Активные ОП</b>\n\n" + (
        "\n".join(f"• {c}" for c in channels) if channels else "Список пока пуст."
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="➕ Добавить проверку подписки", callback_data="fs:addchannel")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="fs:panel")],
        ]
    )
    try:
        await call.message.edit_text(text, reply_markup=kb)
    except Exception:  # noqa: BLE001
        await call.message.answer(text, reply_markup=kb)
    await call.answer()


async def _render(call: CallbackQuery, text: str, kb: InlineKeyboardMarkup) -> None:
    try:
        await call.message.edit_text(text, reply_markup=kb)
    except Exception:  # noqa: BLE001
        try:
            await call.message.answer(text, reply_markup=kb)
        except Exception:  # noqa: BLE001
            pass


def _flag(row, name: str) -> bool:
    try:
        return bool(row[name])
    except (KeyError, IndexError, TypeError):
        return False


def _int_setting(row, name: str) -> int:
    try:
        return int(row[name] or 0)
    except (KeyError, IndexError, TypeError, ValueError):
        return 0


@router.callback_query(F.data == "fs:settings")
async def cb_settings(call: CallbackQuery, bot: Bot) -> None:
    if call.message.chat.type not in GROUP_TYPES:
        await call.answer("Настройки доступны в группе.", show_alert=True)
        return
    if not await _is_admin(bot, call.message.chat.id, call.from_user.id):
        await call.answer("Вы не администратор этой группы.", show_alert=True)
        return
    await _render(
        call,
        "⚙️ <b>Настройки</b>\n\nУправляйте параметрами бота в вашей группе.",
        fs_settings_menu(),
    )
    await call.answer()


@router.callback_query(F.data == "fs:autodel")
async def cb_autodel(call: CallbackQuery, bot: Bot) -> None:
    if not await _is_admin(bot, call.message.chat.id, call.from_user.id):
        await call.answer("Вы не администратор этой группы.", show_alert=True)
        return
    row = await DB.get_force_sub_by_chat(call.message.chat.id)
    current = _int_setting(row, "autodelete_sec")
    status = f"включено ({current} сек.)" if current else "выключено"
    await _render(
        call,
        "🕒 <b>Таймер на удаление сообщений бота</b>\n\n"
        "Автоматическое удаление сообщений бота о подписке через заданное время. "
        "Выберите интервал ниже.\n\n"
        f"Статус: <b>{status}</b>",
        fs_autodel_menu(current),
    )
    await call.answer()


@router.callback_query(F.data.startswith("fs:autodel:"))
async def cb_autodel_set(call: CallbackQuery, bot: Bot) -> None:
    if not await _is_admin(bot, call.message.chat.id, call.from_user.id):
        await call.answer("Вы не администратор этой группы.", show_alert=True)
        return
    try:
        seconds = int(call.data.rsplit(":", 1)[-1])
    except ValueError:
        await call.answer()
        return
    if seconds not in {0, 15, 30, 45, 60, 120, 180, 240, 300}:
        await call.answer()
        return
    await DB.set_force_setting(call.message.chat.id, "autodelete_sec", seconds)
    status = f"включено ({seconds} сек.)" if seconds else "выключено"
    await _render(
        call,
        "🕒 <b>Таймер на удаление сообщений бота</b>\n\n"
        "Автоматическое удаление сообщений бота о подписке через заданное время. "
        "Выберите интервал ниже.\n\n"
        f"Статус: <b>{status}</b>",
        fs_autodel_menu(seconds),
    )
    await call.answer("Сохранено")


@router.callback_query(F.data == "fs:hidelinks")
async def cb_hidelinks(call: CallbackQuery, bot: Bot) -> None:
    if not await _is_admin(bot, call.message.chat.id, call.from_user.id):
        await call.answer("Вы не администратор этой группы.", show_alert=True)
        return
    row = await DB.get_force_sub_by_chat(call.message.chat.id)
    enabled = _flag(row, "hide_links")
    await _render(
        call,
        "🔗 <b>Скрыть ссылки</b>\n\n"
        "Убирает текстовые ссылки из сообщения о подписке. Остаются только кнопки.\n\n"
        f"Статус: <b>{'включено' if enabled else 'выключено'}</b>",
        fs_toggle_menu("hidelinks", enabled),
    )
    await call.answer()


@router.callback_query(F.data.startswith("fs:hidelinks:"))
async def cb_hidelinks_set(call: CallbackQuery, bot: Bot) -> None:
    if not await _is_admin(bot, call.message.chat.id, call.from_user.id):
        await call.answer("Вы не администратор этой группы.", show_alert=True)
        return
    enabled = call.data.endswith(":on")
    await DB.set_force_setting(call.message.chat.id, "hide_links", int(enabled))
    await _render(
        call,
        "🔗 <b>Скрыть ссылки</b>\n\n"
        "Убирает текстовые ссылки из сообщения о подписке. Остаются только кнопки.\n\n"
        f"Статус: <b>{'включено' if enabled else 'выключено'}</b>",
        fs_toggle_menu("hidelinks", enabled),
    )
    await call.answer("Сохранено")


@router.callback_query(F.data == "fs:ephemeral")
async def cb_ephemeral(call: CallbackQuery, bot: Bot) -> None:
    if not await _is_admin(bot, call.message.chat.id, call.from_user.id):
        await call.answer("Вы не администратор этой группы.", show_alert=True)
        return
    row = await DB.get_force_sub_by_chat(call.message.chat.id)
    enabled = _flag(row, "ephemeral")
    await _render(
        call,
        "👁 <b>Эфемерные сообщения</b>\n\n"
        "При проверке обязательной подписки сообщение увидит только пользователь, "
        "которому нужно выполнить условия подписки. Для остальных участников оно будет "
        "скрыто, чтобы избежать лишнего шума.\n\n"
        "❗ Доставка не гарантирована — офлайн или старые клиенты могут не увидеть "
        "сообщение (их сообщение всё равно удаляется). Для гарантированного показа "
        "с минимумом шума лучше публичный промпт + автоудаление.\n\n"
        f"Статус: <b>{'включено' if enabled else 'выключено'}</b>",
        fs_toggle_menu("ephemeral", enabled),
    )
    await call.answer()


@router.callback_query(F.data.startswith("fs:ephemeral:"))
async def cb_ephemeral_set(call: CallbackQuery, bot: Bot) -> None:
    if not await _is_admin(bot, call.message.chat.id, call.from_user.id):
        await call.answer("Вы не администратор этой группы.", show_alert=True)
        return
    enabled = call.data.endswith(":on")
    await DB.set_force_setting(call.message.chat.id, "ephemeral", int(enabled))
    await _render(
        call,
        "👁 <b>Эфемерные сообщения</b>\n\n"
        "При проверке обязательной подписки сообщение увидит только пользователь, "
        "которому нужно выполнить условия подписки. Для остальных участников оно будет "
        "скрыто, чтобы избежать лишнего шума.\n\n"
        "❗ Доставка не гарантирована — офлайн или старые клиенты могут не увидеть "
        "сообщение (их сообщение всё равно удаляется). Для гарантированного показа "
        "с минимумом шума лучше публичный промпт + автоудаление.\n\n"
        f"Статус: <b>{'включено' if enabled else 'выключено'}</b>",
        fs_toggle_menu("ephemeral", enabled),
    )
    await call.answer("Сохранено")


@router.callback_query(F.data == "fs:topics")
async def cb_topics(call: CallbackQuery, bot: Bot) -> None:
    if not await _is_admin(bot, call.message.chat.id, call.from_user.id):
        await call.answer("Вы не администратор этой группы.", show_alert=True)
        return
    is_forum = bool(getattr(call.message.chat, "is_forum", False))
    text = (
        "🧵 <b>Управление ветками</b>\n\n"
        + (
            "Группа является форумом. Проверка подписки работает во всех ветках."
            if is_forum
            else "Эта группа не является форумом с топиками."
        )
    )
    await _render(call, text, fs_back_settings())
    await call.answer()


@router.callback_query(F.data == "fs:refresh")
async def cb_refresh(call: CallbackQuery, bot: Bot) -> None:
    if not await _is_admin(bot, call.message.chat.id, call.from_user.id):
        await call.answer("Вы не администратор этой группы.", show_alert=True)
        return
    count = await _refresh_admins(bot, call.message.chat.id)
    await call.answer(f"✅ Кэш админов обновлён: {count}", show_alert=True)


@router.callback_query(F.data == "fs:premium")
async def cb_premium(call: CallbackQuery) -> None:
    text = (
        "⭐ <b>Премиум</b>\n\n"
        "Премиум снимает ограничения на количество проверок подписки "
        "и ускоряет модерацию заданий.\n\n"
        "Оформить можно в личных сообщениях с ботом."
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="➡️ Управлять в личных сообщениях", url=f"https://t.me/{CONFIG.username}")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="fs:panel")],
        ]
    )
    try:
        await call.message.edit_text(text, reply_markup=kb)
    except Exception:  # noqa: BLE001
        await call.message.answer(text, reply_markup=kb)
    await call.answer()


@router.callback_query(F.data == "fs:commands")
async def cb_commands(call: CallbackQuery) -> None:
    await call.message.answer(
        "⌨️ <b>Команды для админов группы</b>\n\n"
        "/setsub @канал — добавить канал в проверку\n"
        "/delsub @канал — убрать канал\n"
        "/subs — список каналов\n"
        "/checksub — проверить подписку у себя\n"
        "/reload — обновить кэш админов"
    )
    await call.answer()


# ---------- добавление проверки ----------


@router.message(ForceSubState.add_channel)
async def process_add_channel(message: Message, state: FSMContext, bot: Bot) -> None:
    text = (message.text or "").strip()
    if text in {"/cancel", "отмена"}:
        await state.clear()
        await message.answer("Добавление отменено.")
        return
    target = _parse_target(text)
    if not target:
        await message.answer("Не понял username. Пришлите @username канала, группы или бота.")
        return
    data = await state.get_data()
    chat_id = int(data.get("fs_chat") or message.chat.id)
    if not await _is_admin(bot, chat_id, message.from_user.id):
        await state.clear()
        await message.answer("Вы не администратор этой группы.")
        return
    row = await DB.get_force_sub_by_chat(chat_id)
    if not row:
        await DB.upsert_force_sub(message.from_user.id, chat_id, message.chat.title or "")
        row = await DB.get_force_sub_by_chat(chat_id)
    channels = _channels(row)
    if target in channels:
        await state.clear()
        await message.answer("Этот канал уже в списке проверки.")
        return
    channels.append(target)
    await DB.set_force_channels(int(row["owner_id"]), chat_id, ",".join(channels))
    await state.clear()
    await message.answer(f"✅ {target} добавлен в проверку подписки.")
    if message.chat.type in GROUP_TYPES:
        await message.answer(_panel_text(message.chat), reply_markup=group_panel_menu())


@router.message(Command("setsub"))
async def cmd_setsub(message: Message, command: CommandObject, bot: Bot) -> None:
    if message.chat.type not in GROUP_TYPES:
        await message.answer("Команда работает только в группе.")
        return
    if not message.from_user or not await _is_admin(bot, message.chat.id, message.from_user.id):
        await message.answer("Команда доступна только администраторам группы.")
        return
    target = _parse_target(command.args or "")
    if not target:
        await message.answer("Формат: /setsub @канал")
        return
    row = await DB.get_force_sub_by_chat(message.chat.id)
    if not row:
        await DB.upsert_force_sub(message.from_user.id, message.chat.id, message.chat.title or "")
        row = await DB.get_force_sub_by_chat(message.chat.id)
    channels = _channels(row)
    if target in channels:
        await message.answer("Уже в списке.")
        return
    channels.append(target)
    await DB.set_force_channels(int(row["owner_id"]), message.chat.id, ",".join(channels))
    await message.answer(f"✅ Канал {target} добавлен в проверку подписки.")


@router.message(Command("delsub"))
async def cmd_delsub(message: Message, command: CommandObject, bot: Bot) -> None:
    if message.chat.type not in GROUP_TYPES:
        await message.answer("Команда работает только в группе.")
        return
    if not message.from_user or not await _is_admin(bot, message.chat.id, message.from_user.id):
        await message.answer("Команда доступна только администраторам группы.")
        return
    target = _parse_target(command.args or "")
    if not target:
        await message.answer("Формат: /delsub @канал")
        return
    row = await DB.get_force_sub_by_chat(message.chat.id)
    if not row:
        await message.answer("Проверка не настроена.")
        return
    channels = [c for c in _channels(row) if c != target]
    await DB.set_force_channels(int(row["owner_id"]), message.chat.id, ",".join(channels))
    await message.answer(f"➖ {target} убран из проверки.")


@router.message(Command("subs"))
async def cmd_subs(message: Message) -> None:
    if message.chat.type not in GROUP_TYPES:
        await message.answer("Команда работает только в группе.")
        return
    row = await DB.get_force_sub_by_chat(message.chat.id)
    channels = _channels(row)
    await message.answer("📋 " + (", ".join(channels) if channels else "список пуст"))


@router.message(Command("checksub"))
async def cmd_checksub(message: Message, bot: Bot) -> None:
    if message.chat.type not in GROUP_TYPES:
        await message.answer("Команда работает только в группе.")
        return
    ok = await _check_user(bot, message.from_user.id, message.chat.id)
    await message.answer("✅ Подписка подтверждена" if ok else "❌ Вы не подписаны на все каналы")


@router.callback_query(F.data == "fs:check")
async def cb_check_self(call: CallbackQuery, bot: Bot) -> None:
    ok = await _check_user(bot, call.from_user.id, call.message.chat.id)
    if not ok:
        await call.answer("❌ Вы не подписаны на все каналы", show_alert=True)
        return
    try:
        await call.message.delete()
    except Exception:  # noqa: BLE001
        pass
    await call.answer("✅ Подписка подтверждена", show_alert=True)


async def _check_user(bot: Bot, user_id: int, chat_id: int) -> bool:
    row = await DB.get_force_sub_by_chat(chat_id)
    if not row:
        return True
    channels = _channels(row)
    if not channels:
        return True
    for channel in channels:
        try:
            chat = await bot.get_chat(channel)
        except Exception:  # noqa: BLE001
            continue
        try:
            status = await is_subscribed(bot, chat.id, user_id)
        except Exception:  # noqa: BLE001
            continue
        if status is False:
            return False
    return True


@router.my_chat_member()
async def on_bot_added(event: ChatMemberUpdated, bot: Bot) -> None:
    if event.chat.type not in GROUP_TYPES:
        return
    old = event.old_chat_member.status
    new = event.new_chat_member.status
    if old in {"left", "kicked"} and new in {"member", "administrator"}:
        await DB.upsert_force_sub(event.from_user.id, event.chat.id, event.chat.title or "")
        try:
            await bot.send_message(
                event.chat.id,
                T.FORCED_SUB_LANG_INTRO,
                reply_markup=language_menu(),
            )
        except Exception:  # noqa: BLE001
            log.exception("cannot send language picker to %s", event.chat.id)


# ---------- удаление сообщений неподписавшихся ----------

_warned: dict[tuple[int, int], float] = {}
_pending_removals: set[asyncio.Task] = set()
WARNING_TTL = 15
WARNING_COOLDOWN = 300


async def _delete_later(message: Message, delay: int = WARNING_TTL) -> None:
    await asyncio.sleep(delay)
    try:
        await message.delete()
    except Exception:  # noqa: BLE001
        pass


def _schedule_warning_removal(message: Message, delay: int = WARNING_TTL) -> None:
    task = asyncio.create_task(_delete_later(message, delay))
    _pending_removals.add(task)
    task.add_done_callback(_pending_removals.discard)


@router.message(F.chat.type.in_(GROUP_TYPES))
async def enforce_subscription(message: Message, bot: Bot) -> None:
    if not message.from_user or message.from_user.is_bot or message.sender_chat:
        return
    if message.text and message.text.startswith("/"):
        return
    row = await DB.get_force_sub_by_chat(message.chat.id)
    if not row or not _channels(row):
        return
    if await _is_admin(bot, message.chat.id, message.from_user.id):
        return
    if await _check_user(bot, message.from_user.id, message.chat.id):
        return
    try:
        await message.delete()
    except Exception:  # noqa: BLE001
        return
    key = (message.chat.id, message.from_user.id)
    now = time.monotonic()
    for old_key, sent_at in tuple(_warned.items()):
        if now - sent_at >= WARNING_COOLDOWN:
            del _warned[old_key]
    if key in _warned:
        return
    _warned[key] = now

    channels = _channels(row)
    hide_links = _flag(row, "hide_links")
    ephemeral = _flag(row, "ephemeral")
    autodel = _int_setting(row, "autodelete_sec")
    text = T.FORCED_SUB_WARNING
    if not hide_links and channels:
        text += "\n\n" + "\n".join(f"• {c}" for c in channels)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ Проверить подписку", callback_data="fs:check")]
        ]
    )
    kwargs: dict = {"reply_markup": kb}
    if ephemeral:
        # Bot API 9.x: сообщение видит только адресат, для остальных оно скрыто.
        kwargs["receiver_user_id"] = message.from_user.id
    warning = None
    try:
        warning = await bot.send_message(message.chat.id, text, **kwargs)
    except Exception:  # noqa: BLE001
        try:
            warning = await message.answer(text, reply_markup=kb)
        except Exception:  # noqa: BLE001
            return
    if autodel:
        _schedule_warning_removal(warning, autodel)
