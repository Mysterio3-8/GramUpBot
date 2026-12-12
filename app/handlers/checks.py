"""Чеки (мультичеки): создание ссылки-чека на N получателей."""
from __future__ import annotations

import secrets

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from ..config import BRAND, CONFIG
from ..db import DB
from ..keyboards import check_menu, check_type_menu, verify_menu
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


async def _show_verification(target: Message) -> None:
    private_chat = target.chat.type == "private"
    text = T.CHECK_GATE if private_chat else "Для создания чека откройте «Чеки» в личном чате с ботом."
    await target.answer(text, reply_markup=verify_menu(private_chat=private_chat))


async def _show_menu(target: Message, user_id: int) -> None:
    user = await DB.get_user(user_id)
    if user and user["banned"]:
        await target.answer("Чеки недоступны для этого аккаунта.")
        return
    if not user or not user["verified"]:
        await _show_verification(target)
        return
    await answer_card(
        target,
        "05_checks",
        T.CHECK_MENU,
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
    # Старые сообщения должны открыть новый путь, а не менять флаг в БД.
    await _show_menu(call.message, call.from_user.id)
    await call.answer()


@router.callback_query(F.data.startswith("check:type:"))
async def cb_type(call: CallbackQuery) -> None:
    kind = call.data.rsplit(":", 1)[-1]
    if kind not in {"personal", "multi"}:
        await call.answer()
        return
    text = T.CHECK_PERSONAL if kind == "personal" else T.CHECK_MULTI
    await call.message.answer(text, reply_markup=check_type_menu(kind))
    await call.answer()


@router.callback_query(F.data.startswith("check:create"))
async def cb_create(call: CallbackQuery, state: FSMContext) -> None:
    raw = getattr(call, "data", "")
    parts = raw.split(":")
    kind = parts[2] if len(parts) > 2 else ("multi" if not raw else "")
    if kind not in {"personal", "multi"}:
        await _show_menu(call.message, call.from_user.id)
        await call.answer()
        return
    user = await DB.get_user(call.from_user.id)
    if not user or not user["verified"] or user["banned"]:
        await _show_menu(call.message, call.from_user.id)
        await call.answer()
        return
    if not wallet.unlimited(call.from_user.id) and wallet.real_balance(user) < 1000:
        await call.message.answer(T.CHECK_NO_MONEY.format(cur=BRAND.currency))
        await call.answer()
        return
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
    await state.update_data(check_kind=kind)
    await state.set_state(CheckState.amount)
    await call.message.answer(
        f"Введите сумму чека в {BRAND.currency}.\n"
        "Она спишется с баланса сразу."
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
    if not user or not user["verified"] or user["banned"]:
        await state.clear()
        await _show_menu(message, message.from_user.id)
        return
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
    data = await state.get_data()
    if data.get("check_kind") == "personal":
        await _create_check(message, state, amount, 1)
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
    await _create_check(message, state, amount, qty)


async def _create_check(message: Message, state: FSMContext, amount: int, qty: int) -> None:
    per_user = amount // qty
    code = secrets.token_urlsafe(12)
    limit, _ = await _limit_state(message.from_user.id)
    check_id = await DB.create_funded_check(
        message.from_user.id, amount, qty, per_user, code, limit=limit,
        unlimited=wallet.unlimited(message.from_user.id),
    )
    if check_id is None:
        await state.clear()
        await message.answer(
            "Чек не создан: стартовый бонус нельзя отправить чеком.\n"
            "Заработайте на заданиях или пополните баланс."
        )
        return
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
