"""Кабинет: баланс, пополнение (Telegram Stars), рефералка, уровни, язык, уведомления."""
from __future__ import annotations

import secrets

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LabeledPrice,
    Message,
    PreCheckoutQuery,
)

from ..config import BRAND, CONFIG
from ..db import DB
from ..keyboards import (
    cabinet_menu,
    levels_menu,
    referral_menu,
    topup_menu,
)
from .. import texts as T
from ..services import levels
from ..services import wallet
from ..services.media import answer_card
from ..services.tasks import add_xp, pay_referral_topup

router = Router()


class CabinetState(StatesGroup):
    waiting_amount = State()


async def cabinet_text(user_id: int) -> str:
    user = await DB.get_user(user_id)
    if not user:
        return "Профиль не найден. Нажмите /start"
    refs = await DB.count_refs(user_id)
    level, cur, target, label = levels.progress(int(user["xp"]), refs)
    return T.CABINET.format(
        uid=user_id,
        level=level.title,
        progress=label,
        balance=wallet.fmt_balance(user_id, int(user["balance"])),
        cur=BRAND.currency,
    )


@router.message(F.text == "👤 Мой кабинет")
async def txt_cabinet(message: Message) -> None:
    user = await DB.get_user(message.from_user.id)
    notify = bool(user["notify"]) if user else True
    await answer_card(
        message, "04_account", await cabinet_text(message.from_user.id), reply_markup=cabinet_menu(notify)
    )


@router.callback_query(F.data == "cab:menu")
async def cb_cabinet(call: CallbackQuery) -> None:
    user = await DB.get_user(call.from_user.id)
    notify = bool(user["notify"]) if user else True
    await answer_card(
        call.message,
        "04_account",
        await cabinet_text(call.from_user.id),
        reply_markup=cabinet_menu(notify),
    )
    await call.answer()


@router.callback_query(F.data == "cab:ref")
async def cb_ref(call: CallbackQuery) -> None:
    user = await DB.get_user(call.from_user.id)
    refs = await DB.count_refs(call.from_user.id)
    level = levels.current_level(int(user["xp"] or 0), refs)
    link = f"https://t.me/{CONFIG.username}?start={call.from_user.id}"
    earned_topup, earned_task = await DB.refs_earned_by_type(call.from_user.id)
    await answer_card(
        call.message,
        "06_referral",
        T.REFERRAL.format(
            brand=BRAND.name,
            cur=BRAND.currency,
            bonus=T.fmt(CONFIG.referral_bonus),
            topup=level.ref_topup_pct,
            task=level.ref_task_pct,
            level=level.title,
            link=link,
            refs=refs,
            earned_topup=T.fmt(earned_topup),
            earned_task=T.fmt(earned_task),
        ),
        reply_markup=referral_menu(link),
    )
    await call.answer()


@router.callback_query(F.data == "cab:levels")
async def cb_levels(call: CallbackQuery) -> None:
    refs = await DB.count_refs(call.from_user.id)
    user = await DB.get_user(call.from_user.id)
    level, _, _, label = levels.progress(int(user["xp"] or 0), refs)
    await answer_card(
        call.message,
        "07_levels",
        T.LEVELS_INFO.format(
            level=level.title,
            progress=label,
            days=CONFIG.subscribe_hold_days,
        ),
        reply_markup=levels_menu(),
    )
    await call.answer()


@router.callback_query(F.data == "cab:levels_info")
async def cb_levels_info(call: CallbackQuery) -> None:
    parts = [T.LEVELS_TABLE_HEADER.format(days=CONFIG.subscribe_hold_days)]
    for lvl in levels.LEVELS:
        if lvl.xp_max is not None:
            cond = f"{T.fmt(lvl.xp_min)}–{T.fmt(lvl.xp_max)} XP"
        elif lvl.refs_required:
            cond = f"{lvl.refs_required} рефералов"
        else:
            cond = f"{T.fmt(lvl.xp_min)}+ XP"
        if lvl.number <= 4:
            limit = levels.check_limit(lvl).replace(BRAND.currency, "монет")
            limit_line = f"🧾 Лимит на создание чеков: {limit}"
        else:
            limit_line = "🧾 Лимит на чеки: ∞"
        parts.append(
            f"\n<b>Уровень {lvl.number} ({lvl.icon} {lvl.title}):</b>\n"
            f"📊 Условия: {cond}\n"
            f"{limit_line}\n"
            f"🤝 Реферальный бонус: {lvl.ref_topup_pct:g}% от пополнений, "
            f"{lvl.ref_task_pct:g}% от выполнения заданий.\n"
        )
    await call.message.answer("".join(parts), reply_markup=levels_menu())
    await call.answer()


@router.callback_query(F.data == "cab:lang")
async def cb_lang(call: CallbackQuery) -> None:
    user = await DB.get_user(call.from_user.id)
    current = user["lang"] if user else "ru"
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=("· Русский ·" if current == "ru" else "Русский"), callback_data="cab:lang:ru")],
            [InlineKeyboardButton(text=("· English ·" if current == "en" else "English"), callback_data="cab:lang:en")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="cab:menu")],
        ]
    )
    await call.message.answer("🌐 <b>Язык интерфейса</b>", reply_markup=kb)
    await call.answer()


@router.callback_query(F.data.startswith("cab:lang:"))
async def cb_lang_set(call: CallbackQuery) -> None:
    lang = call.data.split(":")[2]
    await DB.set_field(call.from_user.id, "lang", lang)
    await call.answer("Готово" if lang == "ru" else "Done")
    await call.message.answer("🌐 Язык сохранён." if lang == "ru" else "🌐 Language saved.")


def _notify_kb(enabled: bool) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(
                text="🔔 Включены" if enabled else "🔕 Отключены",
                callback_data="cab:notify:toggle",
            )],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="cab:menu")],
        ]
    )


@router.callback_query(F.data == "cab:notify")
async def cb_notify(call: CallbackQuery) -> None:
    user = await DB.get_user(call.from_user.id)
    enabled = bool(user["notify"]) if user else True
    await call.message.answer(
        "Уведомления о новых заданиях и начислениях.",
        reply_markup=_notify_kb(enabled),
    )
    await call.answer()


@router.callback_query(F.data == "cab:notify:toggle")
async def cb_notify_toggle(call: CallbackQuery) -> None:
    user = await DB.get_user(call.from_user.id)
    new_value = 0 if (user and user["notify"]) else 1
    await DB.set_field(call.from_user.id, "notify", new_value)
    await call.answer("Включены" if new_value else "Отключены")
    try:
        await call.message.edit_reply_markup(reply_markup=_notify_kb(bool(new_value)))
    except TelegramBadRequest:
        pass


# ---------------- пополнение ----------------

@router.callback_query(F.data == "cab:topup")
async def cb_topup(call: CallbackQuery) -> None:
    await call.message.answer(
        T.TOPUP_MENU.format(
            cur=BRAND.currency,
            manager=BRAND.manager,
        ),
        reply_markup=topup_menu(CONFIG.tron_per_star),
    )
    await call.answer()


@router.callback_query(F.data.startswith("topup:pack:"))
async def cb_topup_pack(call: CallbackQuery, bot: Bot) -> None:
    stars = int(call.data.split(":")[2])
    await _send_invoice(
        bot, call.message.chat.id, call.from_user.id, stars, amount=CONFIG.pack_amount(stars)
    )
    await call.answer()


@router.callback_query(F.data == "topup:custom")
async def cb_topup_custom(call: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(CabinetState.waiting_amount)
    await call.message.answer(
        f"Введите сумму в {BRAND.currency} (минимум {T.fmt(CONFIG.to_rate(CONFIG.min_topup_stars))}).\n"
    )
    await call.answer()


@router.message(CabinetState.waiting_amount)
async def process_custom_amount(message: Message, state: FSMContext, bot: Bot) -> None:
    try:
        amount = int((message.text or "").replace(" ", ""))
    except ValueError:
        await message.answer("Введите число.")
        return
    stars = CONFIG.to_stars(amount)
    await state.clear()
    await _send_invoice(bot, message.chat.id, message.from_user.id, stars)


async def _send_invoice(bot: Bot, chat_id: int, user_id: int, stars: int, *, amount: int | None = None) -> None:
    if amount is None:
        amount = CONFIG.to_rate(stars)
    payload = f"topup:{user_id}:{stars}:{secrets.token_hex(4)}"
    await DB.create_topup(user_id, stars, amount, payload)
    await bot.send_invoice(
        chat_id=chat_id,
        title=f"Пополнение {BRAND.name}",
        description=f"{T.fmt(amount)} {BRAND.currency} на баланс",
        payload=payload,
        provider_token="",
        currency="XTR",
        prices=[LabeledPrice(label=f"{T.fmt(amount)} {BRAND.currency}", amount=stars)],
    )


@router.pre_checkout_query()
async def pre_checkout(query: PreCheckoutQuery) -> None:
    pending = query.currency == "XTR" and await DB.fetch_one(
        "SELECT id FROM topups WHERE payload=? AND user_id=? AND stars=? AND status='pending'",
        (query.invoice_payload, query.from_user.id, query.total_amount),
    )
    if pending:
        await query.answer(ok=True)
    else:
        await query.answer(ok=False, error_message="Счёт устарел. Создайте новый в боте.")


@router.message(F.successful_payment)
async def on_paid(message: Message, bot: Bot) -> None:
    payment = message.successful_payment
    payload = payment.invoice_payload
    if payment.currency != "XTR" or not message.from_user:
        return
    row = await DB.complete_topup(payload, user_id=message.from_user.id, stars=payment.total_amount)
    if not row:
        await message.answer("Платёж получен, но счёт не найден. Напишите в поддержку " + BRAND.support)
        return
    stars = int(row["stars"])
    user_id = int(row["user_id"])
    # The amount was posted atomically with settlement; don't credit it twice.
    await add_xp(bot, user_id, stars * levels.XP_REWARDS["topup_per_star"])
    await pay_referral_topup(user_id, stars)
    await message.answer(
        f"✅ Баланс пополнен на <b>{T.fmt(int(row['amount']))} {BRAND.currency}</b>\n"
        f"Оплачено: {stars} ⭐️",
        reply_markup=cabinet_menu(),
    )
    if row["credited_ref"] is not None:
        try:
            await bot.send_message(
                row["credited_ref"],
                f"🎁 Ваш друг впервые пополнил баланс. Вам начислено {T.fmt(CONFIG.referral_bonus)} {BRAND.currency}.",
            )
        except TelegramBadRequest:
            pass
