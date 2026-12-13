"""Клавиатуры. Reply-клавиатура повторяет структуру оригинала, но с нашим брендом."""
from __future__ import annotations

from urllib.parse import urlsplit

from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
    WebAppInfo,
)

from .config import BRAND, CONFIG
from .texts import CATEGORIES, fmt

LANGUAGES = [
    ("uk", "🇺🇦 Українська"),
    ("ru", "🇷🇺 Русский"),
    ("en", "🇬🇧 English"),
    ("de", "🇩🇪 Deutsch"),
    ("zh", "🇨🇳 中文"),
    ("ar", "🇸🇦 العربية"),
    ("fa", "🇮🇷 فارسی"),
    ("es", "🇪🇸 Español"),
    ("id", "🇮🇩 Bahasa Indonesia"),
    ("pt", "🇵🇹 Português"),
    ("hi", "🇮🇳 हिन्दी"),
    ("bn", "🇧🇩 বাংলা"),
    ("uz", "🇺🇿 O'zbekcha"),
    ("tr", "🇹🇷 Türkçe"),
    ("kk", "🇰🇿 Қазақша"),
    ("fr", "🇫🇷 Français"),
]
LANG_NAMES = dict(LANGUAGES)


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
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔙 Назад", callback_data="menu:main")]])


def cancel_only() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="❌ Отмена", callback_data="ad:cancel")]]
    )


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
        [InlineKeyboardButton(text="📋 Правила", callback_data="info:rules")],
        [InlineKeyboardButton(text="🔙 Назад", callback_data="menu:main")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def advertise_menu(balance: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📢 Канал", callback_data="ad:new:channel"),
             InlineKeyboardButton(text="👥 Группу", callback_data="ad:new:group")],
            [InlineKeyboardButton(text="👁 Пост", callback_data="ad:new:post"),
             InlineKeyboardButton(text="🤖 Бот", callback_data="ad:new:bot")],
            [InlineKeyboardButton(text="⚡ Премиум буст (заряды)", callback_data="ad:new:boost"),
             InlineKeyboardButton(text="❤️ Реакции", callback_data="ad:new:reaction")],
            [InlineKeyboardButton(text="⚙️ Настройки Авто-заданий", callback_data="ad:auto")],
            [InlineKeyboardButton(text="🗂 Мои задания", callback_data="ad:tasks:active")],
            [InlineKeyboardButton(text="🔙 Назад", callback_data="menu:main")],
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
            [InlineKeyboardButton(text="🔄 Проверить", callback_data=f"earn:check:{task_id}")],
        ]
    )


def post_open(link: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="👁 Открыть пост", url=link)]]
    )


def earn_back() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="🔙 Назад", callback_data="menu:earn")]]
    )


TASK_ACTIONS = {
    "channel": "Подписаться",
    "group": "Вступить",
    "bot": "Запустить",
    "reaction": "Реакция",
    "boost": "Забустить",
}


def tasks_list(rows, kind: str, page: int, pages: int) -> InlineKeyboardMarkup:
    """Компактный список заданий одним сообщением — как в оригинале."""
    buttons: list[list[InlineKeyboardButton]] = []
    for task in rows:
        price = fmt(task["price"])
        if kind == "post":
            buttons.append(
                [
                    InlineKeyboardButton(
                        text=f"👁 Просмотр поста +{price} {BRAND.currency}",
                        callback_data=f"earn:view:{task['id']}:{page}",
                    )
                ]
            )
            continue
        action = TASK_ACTIONS.get(kind, "Выполнить")
        buttons.append(
            [
                InlineKeyboardButton(text=f"+{price} | {action}", url=task["link"]),
                InlineKeyboardButton(
                    text="🔄 Проверить",
                    callback_data=f"earn:check:{task['id']}:{kind}:{page}",
                ),
            ]
        )

    pages = max(pages, 1)
    buttons.append(
        [
            InlineKeyboardButton(text="1", callback_data=f"earn:{kind}:0"),
            InlineKeyboardButton(
                text="<", callback_data=f"earn:{kind}:{max(page - 1, 0)}"
            ),
            InlineKeyboardButton(text=str(page + 1), callback_data="noop"),
            InlineKeyboardButton(
                text=">", callback_data=f"earn:{kind}:{min(page + 1, pages - 1)}"
            ),
            InlineKeyboardButton(text=str(pages), callback_data=f"earn:{kind}:{pages - 1}"),
        ]
    )
    if kind != "post":
        buttons.append(
            [
                InlineKeyboardButton(
                    text="❌ Пожаловаться", callback_data=f"earn:report:{kind}:{page}"
                )
            ]
        )
    buttons.append([InlineKeyboardButton(text="🔙 Назад", callback_data="menu:earn")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def tasks_footer(page: int, pages: int, kind: str) -> InlineKeyboardMarkup:
    nav_row = [
        InlineKeyboardButton(text="◀️", callback_data=f"earn:{kind}:{max(page - 1, 0)}"),
        InlineKeyboardButton(text=f"{page + 1}/{max(pages, 1)}", callback_data="noop"),
        InlineKeyboardButton(text="▶️", callback_data=f"earn:{kind}:{min(page + 1, max(pages - 1, 0))}"),
    ]
    return InlineKeyboardMarkup(
        inline_keyboard=[
            nav_row,
            [InlineKeyboardButton(text="❌ Пожаловаться", callback_data=f"earn:report:{kind}:{page}")],
            [InlineKeyboardButton(text="🔙 Назад", callback_data="menu:earn")],
        ]
    )


def report_tasks_menu(rows, kind: str, page: int) -> InlineKeyboardMarkup:
    buttons = [
        [
            InlineKeyboardButton(
                text=f"{row['title']} — {fmt(row['price'])} {BRAND.currency}",
                callback_data=f"earn:rp:{row['id']}",
            )
        ]
        for row in rows
    ]
    buttons.append([InlineKeyboardButton(text="🔙 Назад", callback_data=f"earn:{kind}:{page}")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def report_reasons(task_id: int, kind: str, page: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🚫 Неприемлемый контент", callback_data=f"earn:rpr:{task_id}:content")],
            [InlineKeyboardButton(text="⛔️ Запрещённые услуги", callback_data=f"earn:rpr:{task_id}:forbidden")],
            [InlineKeyboardButton(text="🔗 Нерабочая ссылка", callback_data=f"earn:rpr:{task_id}:broken")],
            [InlineKeyboardButton(text="✍️ Другая причина", callback_data=f"earn:rpr:{task_id}:other")],
            [InlineKeyboardButton(text="🙈 Скрыть задание для меня", callback_data=f"earn:hide:{task_id}")],
            [InlineKeyboardButton(text="🔙 Назад", callback_data=f"earn:{kind}:{page}")],
        ]
    )


def report_done(kind: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="⬅️ К заданиям", callback_data=f"earn:{kind}:0")]]
    )


def cabinet_menu(notify: bool = True) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="💳 Пополнить баланс", callback_data="cab:topup")],
            [InlineKeyboardButton(text="👥 Реферальная система", callback_data="cab:ref"),
             InlineKeyboardButton(text="📊 Уровневая система", callback_data="cab:levels")],
            [InlineKeyboardButton(text="🗂 Мои задания", callback_data="ad:tasks:active")],
            [InlineKeyboardButton(text="🌐 Изменить язык", callback_data="cab:lang"),
             InlineKeyboardButton(
                 text="🔔 Отключить уведомления" if notify else "🔕 Включить уведомления",
                 callback_data="cab:notify",
             )],
            [InlineKeyboardButton(text="🔙 Назад", callback_data="menu:main")],
        ]
    )


def topup_menu(tron_per_star: int) -> InlineKeyboardMarkup:
    from .config import CONFIG

    packs = (50, 100, 250, 750, 1499, 2499)
    rows = [
        [InlineKeyboardButton(
            text=f"{fmt(CONFIG.pack_amount(stars))} {BRAND.currency} = {stars}⭐️",
            callback_data=f"topup:pack:{stars}",
        )]
        for stars in packs
    ]
    rows.append([InlineKeyboardButton(text="✏️ Другая сумма", callback_data="topup:custom")])
    rows.append([InlineKeyboardButton(text="🔙 Назад", callback_data="menu:main")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def levels_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="ℹ️ Информация об уровнях", callback_data="cab:levels_info")],
            [InlineKeyboardButton(text="🔙 Назад", callback_data="cab:menu")],
        ]
    )


def referral_menu(link: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🔗 Поделиться ссылкой", url=f"https://t.me/share/url?url={link}")],
            [InlineKeyboardButton(text="🔙 Назад", callback_data="cab:menu")],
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
            [InlineKeyboardButton(text="🔙 Назад", callback_data="menu:advertise")],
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
            [InlineKeyboardButton(text="Персональный", callback_data="check:type:personal"),
             InlineKeyboardButton(text="Мульти-чек", callback_data="check:type:multi")],
            [InlineKeyboardButton(text="🔙 Назад", callback_data="menu:main")],
        ]
    )


def check_type_menu(kind: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🎟 Создать чек", callback_data=f"check:create:{kind}")],
            [InlineKeyboardButton(text="🔙 Назад", callback_data="check:menu")],
        ]
    )


def stats_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="PR TRON | BOT", url=f"https://t.me/{CONFIG.username}")],
        ]
    )


def instruction_menu() -> InlineKeyboardMarkup:
    from .config import BRAND

    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Инструкция", url=BRAND.instruction_link)],
        ]
    )


def verify_menu(*, private_chat: bool = True) -> InlineKeyboardMarkup:
    url = urlsplit(CONFIG.verify_webapp_url)
    rows = []
    if not private_chat:
        rows.append([InlineKeyboardButton(text="Открыть бота", url=f"https://t.me/{CONFIG.username}")])
    elif url.scheme == "https" and url.netloc and not url.username and not url.password:
        rows.append([InlineKeyboardButton(
            text="🛡 Пройти верификацию", web_app=WebAppInfo(url=CONFIG.verify_webapp_url)
        )])
    rows.append([InlineKeyboardButton(text="🔙 Назад", callback_data="menu:main")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def add_to_group_url() -> str:
    return f"https://t.me/{CONFIG.username}?startgroup=true"


def forced_sub_menu(groups: list[tuple[int, str]] | None = None) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = [
        [InlineKeyboardButton(text=f"👥 {title}", callback_data=f"fs:group:{chat_id}")]
        for chat_id, title in (groups or [])
    ]
    rows.append([InlineKeyboardButton(text="➕ Добавить группу", url=add_to_group_url())])
    rows.append([InlineKeyboardButton(text="🔙 Назад", callback_data="menu:main")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def language_menu() -> InlineKeyboardMarkup:
    buttons = [
        InlineKeyboardButton(text=label, callback_data=f"fs:lang:{code}")
        for code, label in LANGUAGES
    ]
    rows = [buttons[i : i + 3] for i in range(0, len(buttons), 3)]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def group_panel_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="➕ Добавить проверку подписки", callback_data="fs:addchannel")],
            [InlineKeyboardButton(text="📋 Активные ОП", callback_data="fs:active")],
            [InlineKeyboardButton(text="⚙️ Настройки", callback_data="fs:settings")],
            [InlineKeyboardButton(text="⭐ Купить Премиум", callback_data="fs:premium")],
            [InlineKeyboardButton(text="🌐 Сменить язык", callback_data="fs:langmenu")],
            [InlineKeyboardButton(text="➡️ Управлять в личных сообщениях", url=f"https://t.me/{CONFIG.username}")],
        ]
    )


def group_panel_back() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="🔙 Назад", callback_data="fs:panel")]]
    )


AUTODELETE_OPTIONS = (
    (15, "15s"),
    (30, "30s"),
    (45, "45s"),
    (60, "1m"),
    (120, "2m"),
    (180, "3m"),
    (240, "4m"),
    (300, "5m"),
)


def fs_settings_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🕒 Автоудаление сообщений", callback_data="fs:autodel")],
            [InlineKeyboardButton(text="🔗 Скрыть ссылки", callback_data="fs:hidelinks")],
            [InlineKeyboardButton(text="👁 Эфемерные сообщения", callback_data="fs:ephemeral")],
            [InlineKeyboardButton(text="🧵 Управление ветками", callback_data="fs:topics")],
            [InlineKeyboardButton(text="🔄 Обновить админа", callback_data="fs:refresh")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="fs:panel")],
        ]
    )


def fs_back_settings() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="fs:settings")]]
    )


def fs_autodel_menu(current: int) -> InlineKeyboardMarkup:
    buttons = [
        InlineKeyboardButton(text=label, callback_data=f"fs:autodel:{sec}")
        for sec, label in AUTODELETE_OPTIONS
    ]
    rows = [buttons[i : i + 4] for i in range(0, len(buttons), 4)]
    if current:
        rows.append([InlineKeyboardButton(text="🚫 Выключить", callback_data="fs:autodel:0")])
    rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="fs:settings")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def fs_toggle_menu(section: str, enabled: bool) -> InlineKeyboardMarkup:
    action = "off" if enabled else "on"
    label = "🚫 Выключить" if enabled else "✅ Включить"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=label, callback_data=f"fs:{section}:{action}")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="fs:settings")],
        ]
    )


def links_menu() -> InlineKeyboardMarkup:
    from .config import BRAND, CONFIG

    rows = [
        [InlineKeyboardButton(text="Инструкции по использованию PR TRON", url=BRAND.instruction_link)],
        [InlineKeyboardButton(text="Политика конфиденциальности", url=BRAND.privacy_link)],
        [InlineKeyboardButton(text="Чат поддержки", url=f"https://t.me/{BRAND.support.lstrip('@')}")],
        [InlineKeyboardButton(text="PR TRON | NEWS", url=BRAND.news_link)],
    ]
    if BRAND.vk_link:
        rows.append([InlineKeyboardButton(text="PR TRON во ВКонтакте", url=BRAND.vk_link)])
    return InlineKeyboardMarkup(inline_keyboard=rows)
