"""Чеки (мультичеки): создание ссылки-чека на N получателей."""
from __future__ import annotations

import secrets

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from ..config import BRAND, CONFIG
from ..db import DB
from ..keyboards import check_menu, verify_menu
from .. import texts as T
from ..services import levels
from ..services import wallet
from ..services.media import answer_card

router = Router()


class CheckState(StatesGroup):
    amount = State()
    qty = State()


async def _limit_state(user_id: int) -> tuple[int | None, int]:
    """(дневной лимит уровня или None, сколько уже создано чеков за сутки)."""
    if wallet.unlimited(user_id):
        return None, 0
    user = await DB.get_user(user_id)
    if not user:
        return None, 0
    # Как в оригинале: дневной лимит применяется только к тем, кто выполнял
    # задания-подписки за последние 7 дней.
    if not await DB.has_recent_subscriptions(user_id, 7):
        return None, 0
    refs = await DB.count_refs(user_id)
    lvl = levels.current_level(int(user["xp"] or 0), refs)
    return lvl.check_limit, await DB.checks_sum_today(user_id)


async def _limit_label(user_id: int) -> str:
    limit, spent = await _limit_state(user_id)
    if limit is None:
        return "∞"
    if limit == 0:
        return "недоступно"
    left = max(limit - spent, 0)
    return f"{T.fmt(limit)} {BRAND.currency}/день · осталось {T.fmt(left)}"


async def _show_menu(target: Message, user_id: int) -> None:
    user = await DB.get_user(user_id)
    if not user or not user["verified"]:
        await target.answer(T.CHECK_GATE, reply_markup=verify_menu())
        return
    await answer_card(
        target,
        "05_checks",
        T.CHECK_MENU.format(
            brand=BRAND.name,
            cur=BRAND.currency,
            limit=await _limit_label(user_id),
            available=wallet.fmt_balance(user_id, wallet.real_balance(user)),
        ),
        reply_markup=check_menu(),
    )


@router.message(F.text == "🧾 Чеки")
async def txt_checks(message: Message) -> None:
    await _show_menu(message, message.from_user.id)


@router.callback_query(F.data == "check:menu")
async def cb_menu(call: CallbackQuery) -> None:
    await _show_menu(call.message, call.from_user.id)
    await call.answer()


@router.callback_query(F.data == "check:verify")
async def cb_verify(call: CallbackQuery) -> None:
    await DB.set_field(call.from_user.id, "verified", 1)
    await call.answer("Верификация пройдена")
    await call.message.answer("🛡 Аккаунт верифицирован. Теперь можно создавать чеки.")
    await _show_menu(call.message, call.from_user.id)


@router.callback_query(F.data == "check:create")
async def cb_create(call: CallbackQuery, state: FSMContext) -> None:
    limit, spent = await _limit_state(call.from_user.id)
    if limit == 0:
        await call.answer("Чеки недоступны на вашем уровне", show_alert=True)
        return
    if limit is not None and spent >= limit:
        await call.answer(
            f"Дневной лимит исчерпан: {T.fmt(limit)} {BRAND.currency} за сутки. "
            "Попробуйте завтра.",
            show_alert=True,
        )
        return
    await state.set_state(CheckState.amount)
    await call.message.answer(
        f"Введите сумму чека в {BRAND.currency}.\n"
        f"Она спишется с баланса сразу.\n\n/cancel — отменить"
    )
    await call.answer()


@router.message(CheckState.amount)
async def process_amount(message: Message, state: FSMContext) -> None:
    try:
        amount = int((message.text or "").replace(" ", ""))
    except ValueError:
        await message.answer("Введите число.")
        return
    user = await DB.get_user(message.from_user.id)
    if amount < 1000:
        await message.answer("Минимальная сумма чека — 1 000.")
        return
    if not wallet.can_afford_real(message.from_user.id, user, amount):
        await message.answer(
            f"Недостаточно средств для чека.\n"
            f"На балансе: <b>{wallet.fmt_balance(message.from_user.id, int(user['balance']))} {BRAND.currency}</b>, "
            f"из них можно отправить: <b>{wallet.fmt_balance(message.from_user.id, wallet.real_balance(user))} {BRAND.currency}</b>.\n\n"
            "Стартовый бонус нельзя перевести чеком — заработайте на заданиях или пополните баланс."
        )
        return
    limit, spent = await _limit_state(message.from_user.id)
    if limit is not None:
        left = max(limit - spent, 0)
        if left <= 0:
            await message.answer(
                f"Дневной лимит чеков исчерпан: {T.fmt(limit)} {BRAND.currency} за сутки. Попробуйте завтра."
            )
            return
        if amount > left:
            await message.answer(
                f"За сутки можно создать чеков на {T.fmt(limit)} {BRAND.currency}.\n"
                f"Осталось: {T.fmt(left)} {BRAND.currency}."
            )
            return
    await state.update_data(amount=amount)
    await state.set_state(CheckState.qty)
    await message.answer("На сколько человек разделить чек? Например: 10")


@router.message(CheckState.qty)
async def process_qty(message: Message, state: FSMContext) -> None:
    try:
        qty = int((message.text or "").replace(" ", ""))
    except ValueError:
        await message.answer("Введите число.")
        return
    data = await state.get_data()
    amount = int(data["amount"])
    if qty < 1 or qty > 1000:
        await message.answer("От 1 до 1000 получателей.")
        return
    per_user = amount // qty
    if per_user < 1:
        await message.answer("Слишком маленькая сумма на человека.")
        return

    if not await wallet.charge_real(message.from_user.id, amount):
        await state.clear()
        await message.answer(
            "Недостаточно средств для чека: стартовый бонус нельзя отправить чеком.\n"
            "Заработайте на заданиях или пополните баланс."
        )
        return
    code = secrets.token_urlsafe(9).replace("-", "").replace("_", "")
    await DB.create_check(message.from_user.id, amount, qty, per_user, code)
    await state.clear()

    link = f"https://t.me/{CONFIG.username}?start=check_{code}"
    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

    kb = InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="🔗 Поделиться чеком", url=f"https://t.me/share/url?url={link}")]]
    )
    await message.answer(
        f"🎟 <b>Чек создан!</b>\n\n"
        f"Сумма: <b>{T.fmt(amount)} {BRAND.currency}</b>\n"
        f"Получателей: {qty} по {T.fmt(per_user)} {BRAND.currency}\n\n"
        f"Ссылка:\n<code>{link}</code>",
        reply_markup=kb,
    )
