"""Раздел «Рекламировать»: создание заданий, управление, статистика, авто-задания."""
from __future__ import annotations

import math
import re

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from ..config import BRAND, CONFIG
from ..db import DB
from ..keyboards import (
    advertise_menu,
    back_only,
    my_tasks_menu,
    task_manage,
)
from .. import texts as T
from ..services import tasks as task_service

router = Router()

KIND_TITLES = {
    "channel": "📢 Канал",
    "group": "👥 Группа",
    "post": "👁 Пост",
    "bot": "🤖 Бот",
    "boost": "⚡ Буст",
    "reaction": "❤️ Реакции",
}


class AdState(StatesGroup):
    waiting_link = State()
    waiting_price = State()
    waiting_qty = State()


async def show_menu(target: Message) -> None:
    user = await DB.get_user(target.from_user.id) if hasattr(target, "from_user") else None
    balance = int(user["balance"]) if user else 0
    await target.answer(
        T.ADVERTISE_MENU.format(balance=T.fmt(balance), cur=BRAND.currency),
        reply_markup=advertise_menu(balance),
    )


@router.message(F.text == "📣 Рекламировать")
async def txt_advertise(message: Message) -> None:
    await show_menu(message)


@router.callback_query(F.data == "menu:advertise")
async def cb_advertise(call: CallbackQuery) -> None:
    await show_menu(call.message)
    await call.answer()


@router.callback_query(F.data == "ad:tasks:active")
async def cb_my_tasks(call: CallbackQuery) -> None:
    await show_tasks(call, "active")
    await call.answer()


@router.callback_query(F.data.startswith("ad:tasks:"))
async def cb_my_tasks_status(call: CallbackQuery) -> None:
    status = call.data.split(":")[2]
    await show_tasks(call, status)
    await call.answer()


async def show_tasks(call: CallbackQuery, status: str) -> None:
    rows = await DB.owner_tasks(call.from_user.id, status)
    total_done = sum(int(r["done"]) for r in rows)
    total_price = sum(int(r["price"]) for r in rows)
    header = (
        f"{T.MY_TASKS_HEADER}\n\n"
        f"👥 {len(rows)} заданий · 👍 {T.fmt(total_done)} выполнений · 💰 {T.fmt(total_price)} {BRAND.currency}"
    )
    await call.message.answer(header, reply_markup=my_tasks_menu(status))
    if not rows:
        await call.message.answer("В этой вкладке пока пусто.")
        return
    for task in rows[:10]:
        text = (
            f"{KIND_TITLES.get(task['kind'], task['kind'])} · <b>{task['title']}</b>\n"
            f"Выполнено: {task['done']}/{task['qty']} · цена: {T.fmt(task['price'])} {BRAND.currency}\n"
            f"Статус: {task['status']}"
        )
        await call.message.answer(text, reply_markup=task_manage(task["id"], task["status"]))


@router.callback_query(F.data.startswith("ad:toggle:"))
async def cb_toggle(call: CallbackQuery) -> None:
    task_id = int(call.data.split(":")[2])
    task = await DB.get_task(task_id)
    if not task or task["owner_id"] != call.from_user.id:
        await call.answer("Нет доступа", show_alert=True)
        return
    new_status = "paused" if task["status"] == "active" else "active"
    await DB.set_task_status(task_id, new_status)
    await call.answer("Обновлено")
    await call.message.edit_reply_markup(reply_markup=task_manage(task_id, new_status))


@router.callback_query(F.data.startswith("ad:stat:"))
async def cb_stat(call: CallbackQuery) -> None:
    task_id = int(call.data.split(":")[2])
    task = await DB.get_task(task_id)
    if not task or task["owner_id"] != call.from_user.id:
        await call.answer("Нет доступа", show_alert=True)
        return
    left = int(task["qty"]) - int(task["done"])
    await call.message.answer(
        f"📊 <b>Статистика задания</b>\n\n"
        f"{KIND_TITLES.get(task['kind'])}\n"
        f"Название: {task['title']}\n"
        f"Ссылка: {task['link']}\n\n"
        f"Выполнено: <b>{task['done']}</b> из {task['qty']}\n"
        f"Осталось: {left}\n"
        f"Цена выполнения: {T.fmt(task['price'])} {BRAND.currency}\n"
        f"Статус: {task['status']}",
        reply_markup=back_only(),
    )
    await call.answer()


@router.callback_query(F.data.startswith("ad:pending:"))
async def cb_pending(call: CallbackQuery) -> None:
    kind = call.data.split(":")[2]
    rows = await DB.pending_submissions(call.from_user.id, kind)
    if not rows:
        await call.answer("Новых заявок нет", show_alert=True)
        return
    await call.message.answer(f"📥 Заявки на проверку ({kind}): {len(rows)}")
    for row in rows[:20]:
        from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="✅ Подтвердить", callback_data=f"ad:ok:{row['task_id']}:{row['user_id']}")],
                [InlineKeyboardButton(text="❌ Отклонить", callback_data=f"ad:no:{row['task_id']}:{row['user_id']}")],
            ]
        )
        await call.message.answer(
            f"👤 Пользователь <code>{row['user_id']}</code>\n"
            f"Задание: {row['title']}\n"
            f"Награда: {T.fmt(row['reward'])} {BRAND.currency}",
            reply_markup=kb,
        )
    await call.answer()


@router.callback_query(F.data.startswith("ad:ok:"))
async def cb_approve(call: CallbackQuery, bot: Bot) -> None:
    _, _, task_id, user_id = call.data.split(":")
    task = await DB.get_task(int(task_id))
    if not task or task["owner_id"] != call.from_user.id:
        await call.answer("Нет доступа", show_alert=True)
        return
    row = await DB.confirm_submission(int(task_id), int(user_id))
    if not row:
        await call.answer("Заявка уже обработана", show_alert=True)
        return
    await task_service.pay_reward(int(user_id), int(row["reward"]), task["kind"])
    await call.message.edit_text(call.message.text + "\n\n✅ Подтверждено")
    try:
        await bot.send_message(int(user_id), T.TASK_DONE.format(price=T.fmt(int(row['reward'])), cur=BRAND.currency))
    except Exception:  # noqa: BLE001
        pass
    await call.answer("Начислено")


@router.callback_query(F.data.startswith("ad:no:"))
async def cb_reject(call: CallbackQuery) -> None:
    _, _, task_id, user_id = call.data.split(":")
    await call.message.edit_text(call.message.text + "\n\n❌ Отклонено")
    await call.answer("Отклонено")


@router.callback_query(F.data == "ad:auto")
async def cb_auto(call: CallbackQuery) -> None:
    enabled = await DB.get_setting(f"auto:{call.from_user.id}") == "1"
    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(
                text="🟢 Включены" if enabled else "⚪️ Выключены",
                callback_data="ad:auto:toggle",
            )],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu:advertise")],
        ]
    )
    await call.message.answer(
        "⚙️ <b>Авто-задания</b>\n\n"
        "Бот сам создаёт задания по расписанию, когда в вашем канале появляется новый пост, "
        "и останавливает их при достижении лимита.\n\n"
        "Настройка доступна после первого задания.",
        reply_markup=kb,
    )
    await call.answer()


@router.callback_query(F.data == "ad:auto:toggle")
async def cb_auto_toggle(call: CallbackQuery) -> None:
    current = await DB.get_setting(f"auto:{call.from_user.id}") == "1"
    await DB.set_setting(f"auto:{call.from_user.id}", "0" if current else "1")
    await call.answer("Выключено" if current else "Включено")


# ---------------- создание задания ----------------

@router.callback_query(F.data.startswith("ad:new:"))
async def cb_new(call: CallbackQuery, state: FSMContext) -> None:
    kind = call.data.split(":")[2]
    await state.set_state(AdState.waiting_link)
    await state.update_data(kind=kind)
    hint = {
        "channel": "Пришлите @username канала или ссылку вида https://t.me/channel.\n"
                   f"❗️ Бот должен быть администратором канала.",
        "group": "Пришлите @username группы или ссылку https://t.me/group.\n"
                 f"❗️ Бот должен быть администратором группы.",
        "post": "Пришлите ссылку на пост: https://t.me/channel/123",
        "bot": "Пришлите @username бота, который нужно запустить.",
        "boost": "Пришлите ссылку на канал, который нужно забустить.",
        "reaction": "Пришлите ссылку на пост, где нужны реакции.",
    }[kind]
    await call.message.answer(
        f"{KIND_TITLES[kind]} — новое задание\n\n{hint}\n\n/cancel — отменить",
    )
    await call.answer()


@router.message(F.text == "/cancel")
async def cmd_cancel(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer("Отменено.", reply_markup=back_only())


def _parse_target(text: str) -> tuple[str | None, int | None, str]:
    """Возвращает (username, chat_id, link)."""
    text = text.strip()
    m = re.match(r"https?://t\.me/([A-Za-z0-9_]{4,})/?$", text)
    if m:
        return m.group(1), None, f"https://t.me/{m.group(1)}"
    m = re.match(r"@?([A-Za-z0-9_]{4,})$", text)
    if m:
        return m.group(1), None, f"https://t.me/{m.group(1)}"
    return None, None, text


@router.message(AdState.waiting_link)
async def process_link(message: Message, state: FSMContext, bot: Bot) -> None:
    data = await state.get_data()
    kind = data["kind"]
    username, chat_id, link = _parse_target(message.text or "")

    title = username or link
    if kind in {"channel", "group"}:
        if not username:
            await message.answer("Не понял ссылку. Пришлите @username канала или https://t.me/…")
            return
        try:
            chat = await bot.get_chat(f"@{username}")
        except Exception:  # noqa: BLE001
            await message.answer("Не вижу такой канал. Добавьте бота администратором и попробуйте снова.")
            return
        chat_id = chat.id
        title = chat.title or username
        admin = await task_service.is_bot_admin(bot, chat_id)
        if not admin:
            await message.answer(
                "❗️ Бот не администратор этого канала.\n"
                "Добавьте его в администраторы и пришлите ссылку ещё раз."
            )
            return

    await state.update_data(link=link, chat_id=chat_id, title=title)
    await state.set_state(AdState.waiting_price)
    cur = BRAND.currency
    await message.answer(
        f"Готово: <b>{title}</b>\n\n"
        f"Сколько {cur} получает исполнитель за одно действие?\n"
        f"Например: 1500\n\n"
        f"Комиссия платформы: {int(CONFIG.platform_fee_percent)}%",
    )


@router.message(AdState.waiting_price)
async def process_price(message: Message, state: FSMContext) -> None:
    try:
        price = int((message.text or "").replace(" ", "").replace("_", ""))
    except ValueError:
        await message.answer("Введите число, например 1500")
        return
    if price < 100:
        await message.answer("Минимум 100 за действие.")
        return
    await state.update_data(price=price)
    await state.set_state(AdState.waiting_qty)
    await message.answer("Сколько выполнений нужно? Например: 100")


@router.message(AdState.waiting_qty)
async def process_qty(message: Message, state: FSMContext) -> None:
    try:
        qty = int((message.text or "").replace(" ", ""))
    except ValueError:
        await message.answer("Введите число, например 100")
        return
    if qty < 1:
        await message.answer("Минимум 1 выполнение.")
        return

    data = await state.get_data()
    price = int(data["price"])
    total = int(price * qty * (1 + CONFIG.platform_fee_percent / 100))
    user = await DB.get_user(message.from_user.id)
    balance = int(user["balance"]) if user else 0

    if balance < total:
        await message.answer(
            f"💳 Недостаточно средств.\n\n"
            f"Нужно: <b>{T.fmt(total)} {BRAND.currency}</b>\n"
            f"На балансе: {T.fmt(balance)} {BRAND.currency}",
            reply_markup=back_only(),
        )
        await state.clear()
        return

    await DB.add_balance(message.from_user.id, -total)
    await DB.create_task(
        owner_id=message.from_user.id,
        kind=data["kind"],
        title=data["title"],
        link=data["link"],
        chat_id=data.get("chat_id"),
        price=price,
        qty=qty,
    )
    await state.clear()
    await message.answer(
        f"✅ Задание создано!\n\n"
        f"{KIND_TITLES[data['kind']]} · {data['title']}\n"
        f"Цена: {T.fmt(price)} {BRAND.currency} · выполнений: {qty}\n"
        f"Списано: <b>{T.fmt(total)} {BRAND.currency}</b>",
        reply_markup=my_tasks_menu("active"),
    )
