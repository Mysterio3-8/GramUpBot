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
    cancel_only,
    my_tasks_menu,
    task_manage,
)
from .. import texts as T
from ..services import tasks as task_service
from ..services import wallet
from ..services.media import answer_card

router = Router()

KIND_TITLES = {
    "channel": "📢 Канал",
    "group": "👥 Группа",
    "post": "👁 Пост",
    "bot": "🤖 Бот",
    "boost": "⚡ Буст",
    "reaction": "❤️ Реакции",
}

# Минимальная цена за действие и рекомендованные значения (как у PR GRAM).
KIND_MIN_PRICE = {
    "channel": 1200,
    "group": 1200,
    "post": 300,
    "bot": 10_000,
    "reaction": 100,
    "boost": 500,
}
KIND_PRICE_HINT = {
    "channel": "например 2 000",
    "group": "например 1 500",
    "post": "например 300",
    "bot": "например 10 000",
    "reaction": "например 200",
    "boost": "например 1 000",
}


class AdState(StatesGroup):
    waiting_link = State()
    waiting_price = State()
    waiting_qty = State()
    auto_link = State()
    auto_price = State()
    auto_qty = State()


async def show_menu(target: Message) -> None:
    user = await DB.get_user(target.from_user.id) if hasattr(target, "from_user") else None
    balance = int(user["balance"]) if user else 0
    user_id = target.from_user.id if hasattr(target, "from_user") else 0
    await answer_card(
        target,
        "03_promote",
        T.ADVERTISE_MENU.format(balance=wallet.fmt_balance(user_id, balance), cur=BRAND.currency),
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
        await answer_card(call.message, "12_empty", "В этой вкладке пока пусто.")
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
    await task_service.pay_reward(int(user_id), int(row["reward"]), task["kind"], bot)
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
    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

    channels = await _auto_channels(call.from_user.id)
    rows = []
    for chat_id, title, price, qty, enabled in channels:
        mark = "🟢" if enabled else "⚪️"
        rows.append([InlineKeyboardButton(
            text=f"{mark} {title} · {T.fmt(price)} / {qty}",
            callback_data=f"ad:auto:switch:{chat_id}",
        )])
    rows.append([InlineKeyboardButton(text="➕ Подключить канал", callback_data="ad:auto:add")])
    rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="menu:advertise")])

    body = (
        "⚙️ <b>Авто-задания</b>\n\n"
        "Подключите канал — и бот будет сам создавать задание на просмотр "
        "каждого нового поста. Задание оплачивается с вашего баланса по цене за выполнение.\n\n"
    )
    if channels:
        body += "Ваши каналы:\n" + "\n".join(
            f"{'🟢' if enabled else '⚪️'} {title} — {T.fmt(price)} {BRAND.currency} × {qty}"
            for _, title, price, qty, enabled in channels
        )
    else:
        body += "Пока ни одного канала не подключено."
    await call.message.answer(body, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await call.answer()


async def _auto_channels(owner_id: int) -> list[tuple[int, str, int, int, bool]]:
    """(chat_id, title, price, qty, enabled) для каналов владельца."""
    out: list[tuple[int, str, int, int, bool]] = []
    for row in await DB.settings_prefix("auto_owner:"):
        if str(row["value"]) != str(owner_id):
            continue
        try:
            chat_id = int(str(row["key"]).split(":", 1)[1])
        except (IndexError, ValueError):
            continue
        cfg = (await DB.get_setting(f"auto_cfg:{chat_id}") or "0:0").split(":")
        try:
            price, qty = int(cfg[0]), int(cfg[1])
        except (IndexError, ValueError):
            price, qty = 0, 0
        title = await DB.get_setting(f"auto_title:{chat_id}") or str(chat_id)
        enabled = await DB.get_setting(f"auto:{chat_id}") == "1"
        out.append((chat_id, title, price, qty, enabled))
    return out


@router.callback_query(F.data.startswith("ad:auto:switch:"))
async def cb_auto_switch(call: CallbackQuery) -> None:
    chat_id = int(call.data.split(":")[3])
    if await DB.get_setting(f"auto_owner:{chat_id}") != str(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    enabled = await DB.get_setting(f"auto:{chat_id}") == "1"
    await DB.set_setting(f"auto:{chat_id}", "0" if enabled else "1")
    await call.answer("Выключено" if enabled else "Включено")
    await cb_auto(call)


@router.callback_query(F.data == "ad:auto:add")
async def cb_auto_add(call: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(AdState.auto_link)
    await call.message.answer(
        "Пришлите @username канала, где бот уже администратор.\n\n/cancel — отменить"
    )
    await call.answer()


@router.message(AdState.auto_link)
async def process_auto_link(message: Message, state: FSMContext, bot: Bot) -> None:
    username, _, _ = _parse_target(message.text or "")
    if not username:
        await message.answer("Не понял ссылку. Пришлите @username канала.")
        return
    try:
        chat = await bot.get_chat(f"@{username}")
    except Exception:  # noqa: BLE001
        await message.answer("Не вижу такой канал. Добавьте бота администратором и попробуйте снова.")
        return
    if chat.type != "channel" or not chat.username:
        await message.answer("Это не публичный канал. Подключить можно только канал с юзернеймом.")
        return
    member = await bot.get_chat_member(chat.id, message.from_user.id)
    if member.status not in {"creator", "administrator"}:
        await message.answer("Вы должны быть владельцем или администратором этого канала.")
        return
    if not await task_service.is_bot_admin(bot, chat.id):
        await message.answer(
            "❗️ Бот не администратор этого канала.\n"
            "Добавьте его в администраторы и пришлите ссылку ещё раз."
        )
        return
    await state.update_data(auto_chat_id=chat.id, auto_title=chat.title or username, auto_username=chat.username)
    await state.set_state(AdState.auto_price)
    await message.answer(
        f"Канал: <b>{chat.title}</b>\n\n"
        f"Сколько {BRAND.currency} получает исполнитель за просмотр одного поста?\n"
        f"Например: 300 · минимум 100"
    )


@router.message(AdState.auto_price)
async def process_auto_price(message: Message, state: FSMContext) -> None:
    try:
        price = int((message.text or "").replace(" ", "").replace("_", ""))
    except ValueError:
        await message.answer("Введите число, например 500")
        return
    if price < 100:
        await message.answer("Минимум 100 за выполнение.")
        return
    await state.update_data(auto_price=price)
    await state.set_state(AdState.auto_qty)
    await message.answer("Сколько просмотров нужно на каждый новый пост? Например: 100")


@router.message(AdState.auto_qty)
async def process_auto_qty(message: Message, state: FSMContext) -> None:
    try:
        qty = int((message.text or "").replace(" ", ""))
    except ValueError:
        await message.answer("Введите число, например 100")
        return
    if qty < 1:
        await message.answer("Минимум 1 выполнение.")
        return

    data = await state.get_data()
    chat_id = int(data["auto_chat_id"])
    price = int(data["auto_price"])
    title = str(data["auto_title"])
    total = int(price * qty * (1 + CONFIG.platform_fee_percent / 100))
    user = await DB.get_user(message.from_user.id)
    if not user or not wallet.can_afford(message.from_user.id, int(user["balance"]), total):
        await message.answer(
            f"💳 Недостаточно средств для одного авто-задания.\n\n"
            f"Нужно на каждый пост: <b>{T.fmt(total)} {BRAND.currency}</b>\n"
            f"На балансе: {wallet.fmt_balance(message.from_user.id, int(user['balance']) if user else 0)} {BRAND.currency}",
            reply_markup=back_only(),
        )
        await state.clear()
        return

    await DB.set_setting(f"auto_owner:{chat_id}", str(message.from_user.id))
    await DB.set_setting(f"auto_title:{chat_id}", title)
    await DB.set_setting(f"auto_cfg:{chat_id}", f"{price}:{qty}")
    await DB.set_setting(f"auto:{chat_id}", "1")
    await state.clear()
    await message.answer(
        f"✅ Авто-задания включены для <b>{title}</b>.\n\n"
        f"Каждый новый пост: {T.fmt(price)} {BRAND.currency} × {qty} "
        f"(списывается {T.fmt(total)} {BRAND.currency}).",
        reply_markup=back_only(),
    )


@router.channel_post()
async def on_channel_post(message: Message, bot: Bot) -> None:
    """Новый пост в канале → авто-задание на просмотры, если включено."""
    chat = message.chat
    if await DB.get_setting(f"auto:{chat.id}") != "1":
        return
    cfg = await DB.get_setting(f"auto_cfg:{chat.id}")
    owner_raw = await DB.get_setting(f"auto_owner:{chat.id}")
    if not cfg or not owner_raw:
        return
    try:
        price, qty = (int(part) for part in cfg.split(":")[:2])
        owner_id = int(owner_raw)
    except ValueError:
        return
    if not chat.username:
        return

    total = int(price * qty * (1 + CONFIG.platform_fee_percent / 100))
    owner = await DB.get_user(owner_id)
    if not owner or not wallet.can_afford(owner_id, int(owner["balance"]), total):
        await DB.set_setting(f"auto:{chat.id}", "0")
        try:
            await bot.send_message(
                owner_id,
                f"⚠️ Авто-задания для «{chat.title}» остановлены: недостаточно средств.\n"
                f"Нужно {T.fmt(total)} {BRAND.currency} на задание.",
            )
        except Exception:  # noqa: BLE001
            pass
        return

    link = f"https://t.me/{chat.username}/{message.message_id}"
    await wallet.charge(owner_id, total)
    await DB.create_task(
        owner_id=owner_id,
        kind="post",
        title=chat.title or chat.username,
        link=link,
        chat_id=chat.id,
        price=price,
        qty=qty,
        auto=1,
    )
    try:
        await bot.send_message(
            owner_id,
            f"⚙️ Авто-задание создано: {T.fmt(price)} {BRAND.currency} × {qty}\n{link}",
        )
    except Exception:  # noqa: BLE001
        pass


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
        f"{KIND_TITLES[kind]} — новое задание\n\n{hint}",
        reply_markup=cancel_only(),
    )
    await call.answer()


@router.callback_query(F.data == "ad:cancel")
async def cb_cancel(call: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    try:
        await call.message.delete()
    except Exception:  # noqa: BLE001 - сообщение могло уже исчезнуть
        pass
    await call.message.answer("Отменено.", reply_markup=back_only())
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
    kind = data["kind"]
    await message.answer(
        f"Готово: <b>{title}</b>\n\n"
        f"Сколько {cur} получает исполнитель за одно действие?\n"
        f"{KIND_PRICE_HINT.get(kind, 'например 1 000')}\n\n"
        f"Минимум: {KIND_MIN_PRICE.get(kind, 100)} {cur}. "
        f"Комиссия платформы: {int(CONFIG.platform_fee_percent)}%",
    )


@router.message(AdState.waiting_price)
async def process_price(message: Message, state: FSMContext) -> None:
    try:
        price = int((message.text or "").replace(" ", "").replace("_", ""))
    except ValueError:
        await message.answer("Введите число, например 1000")
        return
    data = await state.get_data()
    min_price = KIND_MIN_PRICE.get(data.get("kind", ""), 100)
    if price < min_price:
        await message.answer(f"Минимум {min_price} {BRAND.currency} за действие.")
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

    if not wallet.can_afford(message.from_user.id, balance, total):
        await message.answer(
            f"💳 Недостаточно средств.\n\n"
            f"Нужно: <b>{T.fmt(total)} {BRAND.currency}</b>\n"
            f"На балансе: {wallet.fmt_balance(message.from_user.id, balance)} {BRAND.currency}",
            reply_markup=back_only(),
        )
        await state.clear()
        return

    await wallet.charge(message.from_user.id, total)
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
