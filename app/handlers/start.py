"""Старт, приветствие, главное меню."""
from __future__ import annotations

import logging
from pathlib import Path

from aiogram import F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import CallbackQuery, FSInputFile, Message

from ..config import ASSETS_DIR, BRAND, CONFIG
from ..db import DB
from ..keyboards import earn_menu, links_menu, main_menu
from .. import texts as T
from ..services import levels
from ..services.media import answer_card

router = Router()
log = logging.getLogger(__name__)


async def send_welcome(message: Message) -> None:
    text = T.WELCOME.format(name=message.from_user.first_name or "друг", brand=BRAND.name, tagline=BRAND.tagline, cur=BRAND.currency)
    video = ASSETS_DIR / "brand" / "welcome.mp4"
    gif = ASSETS_DIR / "brand" / "welcome.gif"
    try:
        if video.exists():
            await message.answer_animation(FSInputFile(video), caption=text)
        elif gif.exists():
            await message.answer_animation(FSInputFile(gif), caption=text)
        else:
            await message.answer(text)
    except Exception:  # noqa: BLE001 - ассет может быть битым/отсутствовать
        log.exception("welcome asset failed")
        await message.answer(text)
    await message.answer(T.MAIN_MENU_HINT, reply_markup=main_menu())


@router.message(CommandStart())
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
    counts = {kind: await DB.tasks_count(kind) for kind in T.CATEGORIES}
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
        "📊 <b>Статистика проекта</b>\n\n"
        f"👥 Пользователей: <b>{T.fmt(stats['users'])}</b>\n"
        f"🗂 Заданий создано: <b>{T.fmt(stats['tasks'])}</b>\n"
        f"✅ Выполнено: <b>{T.fmt(stats['done'])}</b>\n"
        f"🧾 Чеков: <b>{T.fmt(stats['checks'])}</b>\n\n"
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
