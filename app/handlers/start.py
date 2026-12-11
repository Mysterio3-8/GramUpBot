"""Старт, приветствие, главное меню."""
from __future__ import annotations

import hashlib
import html
import logging
import time
from pathlib import Path

from aiogram import F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import (
    CallbackQuery,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from ..config import ASSETS_DIR, BRAND, CONFIG
from ..db import DB
from ..keyboards import earn_menu, links_menu, main_menu
from .. import texts as T
from ..services import levels
from ..services.media import answer_card

router = Router()
log = logging.getLogger(__name__)


async def send_welcome(message: Message) -> None:
    text = T.WELCOME.format(
        name=html.escape(message.from_user.first_name or "друг"),
        brand=html.escape(BRAND.name),
        cur=html.escape(BRAND.currency),
    )
    video = ASSETS_DIR / "brand" / "welcome.mp4"
    gif = ASSETS_DIR / "brand" / "welcome.gif"
    keyboard = main_menu()
    try:
        if video.exists():
            await message.answer_animation(FSInputFile(video), caption=text, reply_markup=keyboard)
            return
        if gif.exists():
            await message.answer_animation(FSInputFile(gif), caption=text, reply_markup=keyboard)
            return
    except Exception:  # noqa: BLE001 - text fallback if the asset cannot be delivered
        log.exception("welcome asset failed")
    await message.answer(text, reply_markup=keyboard)


@router.message(CommandStart(), F.chat.type == "private")
async def cmd_start(message: Message, command: CommandObject) -> None:
    ref_id = None
    payload = (command.args or "").strip()
    if payload.startswith("ref_"):
        payload = payload[4:]
        if payload.isdigit():
            ref_id = int(payload)
    elif payload.startswith("check_"):
        await _claim_check_flow(message, payload[6:])
        return
    elif payload.startswith("web_"):
        await _web_login_flow(message, payload[4:])
        return

    await DB.ensure_user(
        message.from_user.id, message.from_user.username, message.from_user.first_name, ref_id
    )
    await send_welcome(message)


async def _claim_check_flow(message: Message, code: str) -> None:
    await DB.ensure_user(message.from_user.id, message.from_user.username, message.from_user.first_name)
    status, amount = await DB.claim_check(code, message.from_user.id)
    if status == "ok":
        await message.answer(f"🎉 Чек активирован! На баланс зачислено <b>+{T.fmt(amount)} {BRAND.currency}</b>.")
    elif status == "already":
        await message.answer("Вы уже активировали этот чек.")
    elif status == "empty":
        await message.answer("😔 Чек уже разобрали. Спросите новый у отправителя.")
    else:
        await message.answer("Чек не найден.")


def _code_digest(code: str) -> str:
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


async def _web_login_flow(message: Message, code: str) -> None:
    """Вход в веб-админку: /start web_<код> из браузера.

    Показываем, откуда пришёл запрос, и просим подтвердить кнопкой: так чужой
    человек не сможет авторизовать свой браузер, подсунув админу ссылку.
    """
    await DB.ensure_user(message.from_user.id, message.from_user.username, message.from_user.first_name)
    user_id = message.from_user.id
    if len(code) < 16:
        await message.answer("Ссылка входа неполная. Откройте админку и нажмите «Войти» заново.")
        return
    if user_id not in CONFIG.admin_ids:
        await message.answer("⛔ Веб-админка доступна только администраторам бота.")
        await DB.audit(user_id, "login.bot_denied", target="web")
        return

    digest = _code_digest(code)
    row = await DB.fetch_one(
        "SELECT * FROM web_login_codes WHERE code_hash=? AND expires_at>=?",
        (digest, int(time.time())),
    )
    if row is None:
        await message.answer(
            "⌛ Код входа истёк. Вернитесь на страницу админки и нажмите «Войти через Telegram» ещё раз."
        )
        return
    if row["approved_at"]:
        await message.answer("Код уже подтверждён. Страница админки должна открыться сама.")
        return

    ip = html.escape(str(row["ip"] or "неизвестен"))
    ua = html.escape(str(row["ua"] or "неизвестен")[:160])
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ Подтвердить вход", callback_data=f"webok:{digest[:40]}")],
        ]
    )
    await message.answer(
        "🖥 <b>Вход в админку</b>\n\n"
        f"IP: <code>{ip}</code>\n"
        f"Браузер: <code>{ua}</code>\n\n"
        "Если это вы — подтвердите вход. Если запрос не ваш, просто проигнорируйте сообщение.",
        reply_markup=kb,
    )


@router.callback_query(F.data.startswith("webok:"))
async def cb_web_login_ok(call: CallbackQuery) -> None:
    user_id = call.from_user.id
    if user_id not in CONFIG.admin_ids:
        await call.answer("Доступ запрещён", show_alert=True)
        return
    prefix = (call.data or "")[6:]
    if len(prefix) < 32:
        await call.answer("Некорректный код", show_alert=True)
        return
    approved = await DB.approve_login_code_by_prefix(prefix, user_id)
    if not approved:
        await call.answer("Код истёк или уже использован", show_alert=True)
        try:
            await call.message.edit_reply_markup(reply_markup=None)
        except Exception:  # noqa: BLE001
            pass
        return
    await DB.audit(user_id, "login.bot_approved", target="web")
    await call.answer("Вход подтверждён")
    try:
        await call.message.edit_text(
            "✅ <b>Вход подтверждён</b>\n\nВернитесь на страницу админки — она откроется сама.\n"
            "Если браузер не тот, закройте все сессии в разделе «Аудит»."
        )
    except Exception:  # noqa: BLE001
        pass


@router.message(Command("menu"))
async def cmd_menu(message: Message) -> None:
    await message.answer("Главное меню 👇", reply_markup=main_menu())


@router.callback_query(F.data == "menu:main")
async def cb_main(call: CallbackQuery) -> None:
    await call.message.answer("Главное меню 👇", reply_markup=main_menu())
    await call.answer()


@router.callback_query(F.data == "menu:earn")
async def cb_earn(call: CallbackQuery) -> None:
    await show_earn(call.message)


@router.message(F.text == "⚡ Заработать")
async def txt_earn(message: Message) -> None:
    await show_earn(message)


async def show_earn(message: Message) -> None:
    counts = {kind: await DB.tasks_count(kind, message.from_user.id) for kind in T.CATEGORIES}
    await answer_card(
        message,
        "02_earn",
        f"⚡ <b>Заработок</b>\n\n{T.EARN_MENU}",
        reply_markup=earn_menu(counts),
    )


@router.message(F.text == "🔗 Полезные ссылки")
async def txt_links(message: Message) -> None:
    await answer_card(
        message,
        "11_support",
        "🔗 <b>Полезные ссылки</b>\n\nВсё важное — в одном месте.",
        reply_markup=links_menu(),
    )


@router.message(F.text == "📊 Наши боты / Статистика")
async def txt_stats(message: Message) -> None:
    stats = await DB.stats()
    await answer_card(
        message,
        "10_statistics",
        f"📊 <b>Статистика {BRAND.name}</b>\n\n"
        f"👥 Пользователей: <b>{T.fmt(stats['users'])}</b>\n"
        f"сегодня: <b>+{T.fmt(stats['users_today'])}</b>\n\n"
        "<b>Выполнено за всё время:</b>\n"
        f"📢 Подписок на каналы: {T.fmt(stats['channel_done'])}\n"
        f"👥 Вступлений в группы: {T.fmt(stats['group_done'])}\n"
        f"👁 Просмотров: {T.fmt(stats['post_done'])}\n"
        f"❤️ Реакций: {T.fmt(stats['reaction_done'])}\n"
        f"🤖 Переходов в боты: {T.fmt(stats['bot_done'])}\n"
        f"⚡ Premium Boost: {T.fmt(stats['boost_done'])}\n\n"
        "<b>Наши боты</b>\n"
        f"@PRTronBot — основной бот.\n"
        f"{BRAND.support} — поддержка и ответы на обращения.\n\n"
        f"<i>{BRAND.name} — платформа взаимного продвижения.</i>",
        reply_markup=main_menu(),
    )


@router.message(F.text == "📘 Инструкция")
async def txt_help(message: Message) -> None:
    await message.answer(T.HELP_TEXT.format(support=BRAND.support), reply_markup=main_menu())


@router.callback_query(F.data == "info:help")
async def cb_help(call: CallbackQuery) -> None:
    await call.message.answer(T.HELP_TEXT.format(support=BRAND.support), reply_markup=main_menu())
    await call.answer()


@router.callback_query(F.data == "info:rules")
async def cb_rules(call: CallbackQuery) -> None:
    await answer_card(
        call.message,
        "08_rules",
        T.RULES_TEXT.format(days=CONFIG.subscribe_hold_days, support=BRAND.support),
    )
    await call.answer()


@router.callback_query(F.data == "noop")
async def cb_noop(call: CallbackQuery) -> None:
    await call.answer()
