"""Клавиатуры. Reply-клавиатура повторяет структуру оригинала, но с нашим брендом."""
from __future__ import annotations

from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

from .config import BRAND
from .texts import CATEGORIES, fmt


def main_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="⚡ Заработать"), KeyboardButton(text="📣 Рекламировать")],
            [KeyboardButton(text="🧾 Чеки"), KeyboardButton(text="👤 Мой кабинет")],
            [KeyboardButton(text="🔐 ОП (Проверка подписки)"), KeyboardButton(text="📊 Наши боты / Статистика")],
            [KeyboardButton(text="🔗 Полезные ссылки"), KeyboardButton(text="📘 Инструкция")],
        ],
        resize_keyboard=True,
        input_field_placeholder="Выберите раздел",
    )


def back_only() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="menu:main")]])


def earn_menu(counts: dict[str, int]) -> InlineKeyboardMarkup:
    def label(kind: str) -> str:
        icon, name = CATEGORIES[kind]
        return f"{icon} {name} · {counts.get(kind, 0)}"

    rows = [
        [InlineKeyboardButton(text=label("channel"), callback_data="earn:channel:0"),
         InlineKeyboardButton(text=label("group"), callback_data="earn:group:0")],
        [InlineKeyboardButton(text=label("post"), callback_data="earn:post:0"),
         InlineKeyboardButton(text=label("bot"), callback_data="earn:bot:0")],
        [InlineKeyboardButton(text=label("reaction"), callback_data="earn:reaction:0"),
         InlineKeyboardButton(text=label("boost"), callback_data="earn:boost:0")],
        [InlineKeyboardButton(text="📜 Правила", callback_data="info:rules")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu:main")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def advertise_menu(balance: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📢 Канал", callback_data="ad:new:channel"),
             InlineKeyboardButton(text="👥 Группу", callback_data="ad:new:group")],
            [InlineKeyboardButton(text="👁 Пост", callback_data="ad:new:post"),
             InlineKeyboardButton(text="🤖 Бот", callback_data="ad:new:bot")],
            [InlineKeyboardButton(text="⚡ Премиум буст", callback_data="ad:new:boost"),
             InlineKeyboardButton(text="❤️ Реакции", callback_data="ad:new:reaction")],
            [InlineKeyboardButton(text="⚙️ Настройки Авто-заданий", callback_data="ad:auto")],
            [InlineKeyboardButton(text="🗂 Мои задания", callback_data="ad:tasks:active")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu:main")],
        ]
    )


def task_keyboard(task_id: int, link: str, kind: str, subscribed: bool = False) -> InlineKeyboardMarkup:
    action = {
        "channel": "📢 Подписаться",
        "group": "👥 Вступить",
        "post": "👁 Открыть пост",
        "bot": "🤖 Запустить бота",
        "reaction": "❤️ Поставить реакцию",
        "boost": "⚡ Забустить",
    }[kind]
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=action, url=link)],
            [InlineKeyboardButton(text="✅ Проверить", callback_data=f"earn:check:{task_id}")],
        ]
    )


def tasks_footer(page: int, pages: int, kind: str) -> InlineKeyboardMarkup:
    nav_row = [
        InlineKeyboardButton(text="◀️", callback_data=f"earn:{kind}:{max(page - 1, 0)}"),
        InlineKeyboardButton(text=f"{page + 1}/{max(pages, 1)}", callback_data="noop"),
        InlineKeyboardButton(text="▶️", callback_data=f"earn:{kind}:{min(page + 1, max(pages - 1, 0))}"),
    ]
    return InlineKeyboardMarkup(
        inline_keyboard=[
            nav_row,
            [InlineKeyboardButton(text="🚩 Пожаловаться", callback_data=f"earn:report:{kind}")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu:earn")],
        ]
    )


def cabinet_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="💳 Пополнить баланс", callback_data="cab:topup")],
            [InlineKeyboardButton(text="👥 Реферальная система", callback_data="cab:ref"),
             InlineKeyboardButton(text="📊 Уровневая система", callback_data="cab:levels")],
            [InlineKeyboardButton(text="🗂 Мои задания", callback_data="ad:tasks:active")],
            [InlineKeyboardButton(text="🌐 Изменить язык", callback_data="cab:lang"),
             InlineKeyboardButton(text="🔔 Уведомления", callback_data="cab:notify")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu:main")],
        ]
    )


def topup_menu(tron_per_star: int) -> InlineKeyboardMarkup:
    packs = (50, 100, 250, 750, 1499, 2499)
    rows = [
        [InlineKeyboardButton(
            text=f"{fmt(stars * tron_per_star)} {BRAND.currency} = {stars}⭐️",
            callback_data=f"topup:pack:{stars}",
        )]
        for stars in packs
    ]
    rows.append([InlineKeyboardButton(text="✏️ Другая сумма", callback_data="topup:custom")])
    rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="menu:main")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def levels_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="ℹ️ Информация об уровнях", callback_data="cab:levels_info")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="cab:menu")],
        ]
    )


def referral_menu(link: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🔗 Поделиться ссылкой", url=f"https://t.me/share/url?url={link}")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="cab:menu")],
        ]
    )


def my_tasks_menu(status: str = "active") -> InlineKeyboardMarkup:
    marks = {"active": "🟢 В процессе", "finished": "✅ Завершенные", "paused": "⏸ Приостановленные"}
    row = [
        InlineKeyboardButton(
            text=("· " + marks[s] + " ·") if s == status else marks[s], callback_data=f"ad:tasks:{s}"
        )
        for s in ("active", "finished", "paused")
    ]
    return InlineKeyboardMarkup(
        inline_keyboard=[
            row,
            [InlineKeyboardButton(text="❤️ Проверка заданий (реакции)", callback_data="ad:pending:reaction")],
            [InlineKeyboardButton(text="🤖 Проверка заданий (боты)", callback_data="ad:pending:bot")],
            [InlineKeyboardButton(text="➕ Создать новое задание", callback_data="ad:new:channel")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu:advertise")],
        ]
    )


def task_manage(task_id: int, status: str) -> InlineKeyboardMarkup:
    if status == "active":
        toggle = InlineKeyboardButton(text="⏸ Пауза", callback_data=f"ad:toggle:{task_id}")
    else:
        toggle = InlineKeyboardButton(text="▶️ Запустить", callback_data=f"ad:toggle:{task_id}")
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [toggle, InlineKeyboardButton(text="📊 Статистика", callback_data=f"ad:stat:{task_id}")],
            [InlineKeyboardButton(text="⬅️ К списку", callback_data="ad:tasks:active")],
        ]
    )


def check_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🎟 Создать чек", callback_data="check:create")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu:main")],
        ]
    )


def verify_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🛡 Пройти верификацию", callback_data="check:verify")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="check:menu")],
        ]
    )


def forced_sub_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⚙️ Управлять группой", callback_data="fs:manage")],
            [InlineKeyboardButton(text="⌨️ Управление командами", callback_data="fs:commands")],
            [InlineKeyboardButton(text="➕ Добавить бота", url="https://t.me/{username}?startgroup=true".replace("{username}", __import__("app.config", fromlist=["CONFIG"]).CONFIG.username))],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu:main")],
        ]
    )


def links_menu() -> InlineKeyboardMarkup:
    from .config import BRAND, CONFIG

    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="💬 Поддержка", url=f"https://t.me/{BRAND.support.lstrip('@')}")],
            [InlineKeyboardButton(text="📰 Новости", url=BRAND.news_link)],
            [InlineKeyboardButton(text="📘 Инструкция", callback_data="info:help")],
            [InlineKeyboardButton(text="📜 Правила", callback_data="info:rules")],
            [InlineKeyboardButton(text="🤖 Наш бот", url=f"https://t.me/{CONFIG.username}")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu:main")],
        ]
    )
