"""Раздел «Заработать»: список заданий, проверка выполнения, жалобы."""
from __future__ import annotations

import asyncio
import math

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from ..config import BRAND, CONFIG
from ..db import DB
from ..keyboards import (
    earn_back,
    post_open,
    report_done,
    report_reasons,
    report_tasks_menu,
    tasks_list,
)
from .. import texts as T
from ..services import tasks as task_service
from ..services import subscription_retention

router = Router()


class ReportState(StatesGroup):
    reason = State()

PENDING_KINDS = {"bot", "reaction", "boost"}


def _pages(total: int) -> int:
    return max(1, math.ceil(total / CONFIG.task_page_size))


async def _edit(message: Message, text: str, markup=None) -> None:
    """Правит и текст, и подпись фото-карточки — раздел открывается с картинкой."""
    try:
        if message.photo or message.video or message.animation or message.document:
            await message.edit_caption(caption=text, reply_markup=markup)
        else:
            await message.edit_text(text, reply_markup=markup)
    except TelegramBadRequest as exc:
        if "message is not modified" not in str(exc):
            raise


async def _render_message(message: Message, user_id: int, kind: str, page: int) -> None:
    """Один компактный список заданий; пагинация редактирует это же сообщение."""
    total = await DB.tasks_count(kind, user_id)
    pages = _pages(total)
    page = max(0, min(page, pages - 1))
    rows = await DB.available_tasks(kind, user_id, page * CONFIG.task_page_size, CONFIG.task_page_size)

    if not rows:
        await _edit(message, T.TASKS_EMPTY, earn_back())
        return

    text = T.TASKS_HEADER[kind].format(cur=BRAND.currency, days=CONFIG.subscribe_hold_days)
    await _edit(message, text, tasks_list(rows, kind, page, pages))


@router.callback_query(
    F.data.startswith("earn:")
    & ~F.data.startswith("earn:check")
    & ~F.data.startswith("earn:report")
    & ~F.data.startswith("earn:rp")
    & ~F.data.startswith("earn:hide")
    & ~F.data.startswith("earn:view")
)
async def cb_earn(call: CallbackQuery) -> None:
    _, kind, page = call.data.split(":")
    if kind == "boost" and not call.from_user.is_premium:
        await call.answer(
            "Категория ⚡\nPremium boost доступна только пользователям с Telegram Premium",
            show_alert=True,
        )
        return
    if kind == "menu":
        counts = {k: await DB.tasks_count(k, call.from_user.id) for k in T.CATEGORIES}
        from ..keyboards import earn_menu

        await call.message.answer(T.EARN_MENU, reply_markup=earn_menu(counts))
        await call.answer()
        return
    try:
        await _render_message(call.message, call.from_user.id, kind, int(page))
    except ValueError:
        pass
    await call.answer()


async def _refresh(call: CallbackQuery, kind: str, page: int) -> None:
    try:
        await _render_message(call.message, call.from_user.id, kind, page)
    except Exception:  # noqa: BLE001 - список не должен ломать сам факт начисления
        pass


@router.callback_query(F.data.startswith("earn:check:"))
async def cb_check(call: CallbackQuery, bot: Bot) -> None:
    parts = call.data.split(":")
    task_id = int(parts[2])
    page = int(parts[4]) if len(parts) > 4 and parts[4].isdigit() else 0
    task = await DB.get_task(task_id)
    if not task or task["status"] != "active" or task["done"] >= task["qty"]:
        await call.answer("Задание уже недоступно", show_alert=True)
        return

    existing = await DB.get_submission(task_id, call.from_user.id)
    if existing:
        await call.answer(T.TASK_ALREADY, show_alert=True)
        return

    kind = task["kind"]
    price = int(task["price"])

    if kind in {"channel", "group"}:
        if not task["chat_id"]:
            await call.answer("Ошибка задания: нет chat_id", show_alert=True)
            return
        ok = await task_service.is_subscribed(bot, int(task["chat_id"]), call.from_user.id)
        if ok is None:
            await call.answer(
                "Не могу проверить подписку: бот не админ в канале. Сообщите в поддержку.",
                show_alert=True,
            )
            return
        if not ok:
            await call.answer(T.TASK_NOT_YET, show_alert=True)
            return
        award = await subscription_retention.award_subscription(task_id, call.from_user.id, int(task["chat_id"]))
        if award.status == "blocked":
            await call.answer("Задания этого канала или группы временно недоступны.", show_alert=True)
            return
        if award.status != "awarded":
            await call.answer(T.TASK_ALREADY if award.status == "duplicate" else "Задание уже недоступно", show_alert=True)
            return
        await call.answer(
            f"✅ +{T.fmt(award.amount)} {BRAND.currency}. "
            f"Не отписывайтесь {max(CONFIG.subscribe_hold_days, 1)} дн., иначе награда отменится.",
            show_alert=True,
        )
        await subscription_retention.maybe_send_levelup(bot, call.from_user.id, award)
        await _refresh(call, kind, page)
        return

    if kind == "post":
        if not await DB.add_submission(task_id, call.from_user.id, price, "pending"):
            await call.answer(T.TASK_ALREADY, show_alert=True)
            return
        if await DB.confirm_submission(task_id, call.from_user.id) is None:
            await call.answer(T.TASK_ALREADY, show_alert=True)
            return
        await task_service.pay_reward(call.from_user.id, price, "view", bot)
        await call.answer(
            f"✅ Награда +{T.fmt(price)} {BRAND.currency}", show_alert=True
        )
        await _refresh(call, kind, page)
        return

    # боты, реакции, бусты — на подтверждение рекламодателю
    if not await DB.add_submission(task_id, call.from_user.id, price, "pending"):
        await call.answer(T.TASK_ALREADY, show_alert=True)
        return
    await call.answer("⏳ Заявка отправлена. Награда придёт после проверки.", show_alert=True)
    await _refresh(call, kind, page)


POST_VIEW_DELAY = 12


async def _credit_post(
    bot: Bot, message: Message, helper: Message, user_id: int, task_id: int, page: int
) -> None:
    """Начисление за просмотр поста после короткой паузы (кнопки «Проверить» нет)."""
    await asyncio.sleep(POST_VIEW_DELAY)
    task = await DB.get_task(task_id)
    if not task or task["status"] != "active" or task["done"] >= task["qty"]:
        return
    if await DB.get_submission(task_id, user_id):
        return
    price = int(task["price"])
    if not await DB.add_submission(task_id, user_id, price, "pending"):
        return
    if await DB.confirm_submission(task_id, user_id) is None:
        return
    await task_service.pay_reward(user_id, price, "view", bot)
    try:
        await helper.edit_text(T.TASK_DONE.format(price=T.fmt(price), cur=BRAND.currency))
    except Exception:  # noqa: BLE001
        pass
    try:
        await _render_message(message, user_id, "post", page)
    except Exception:  # noqa: BLE001 - сообщение могло быть удалено
        pass


@router.callback_query(F.data.startswith("earn:view:"))
async def cb_view_post(call: CallbackQuery, bot: Bot) -> None:
    parts = call.data.split(":")
    task_id = int(parts[2])
    page = int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else 0
    task = await DB.get_task(task_id)
    if not task or task["kind"] != "post" or task["status"] != "active" or task["done"] >= task["qty"]:
        await call.answer("Задание уже недоступно", show_alert=True)
        return
    if await DB.get_submission(task_id, call.from_user.id):
        await call.answer(T.TASK_ALREADY, show_alert=True)
        return
    await call.answer()
    try:
        helper = await bot.send_message(
            call.from_user.id,
            f"👁 <b>{task['title']}</b>\n\n{T.TASK_POST_OPEN}",
            reply_markup=post_open(task["link"]),
        )
    except Exception:  # noqa: BLE001 - пользователь мог заблокировать бота
        return
    asyncio.create_task(
        _credit_post(bot, call.message, helper, call.from_user.id, task_id, page)
    )


@router.callback_query(F.data.startswith("earn:report:"))
async def cb_report(call: CallbackQuery) -> None:
    parts = call.data.split(":")
    kind = parts[2]
    page = int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else 0
    rows = await DB.available_tasks(
        kind, call.from_user.id, page * CONFIG.task_page_size, CONFIG.task_page_size
    )
    if not rows:
        await call.answer("Список уже обновился", show_alert=True)
        return
    await _edit(
        call.message,
        T.REPORT_PICK.format(noun=T.REPORT_NOUNS.get(kind, "задание")),
        report_tasks_menu(rows, kind, page),
    )
    await call.answer()


@router.callback_query(F.data.startswith("earn:rp:"))
async def cb_report_task(call: CallbackQuery) -> None:
    task_id = int(call.data.split(":")[2])
    task = await DB.get_task(task_id)
    if not task:
        await call.answer("Задание уже удалено", show_alert=True)
        return
    await _edit(call.message, T.REPORT_WHY, report_reasons(task_id, task["kind"], 0))
    await call.answer()


REPORT_REASONS = {
    "content": "Неприемлемый контент",
    "forbidden": "Запрещённые услуги",
    "broken": "Нерабочая ссылка",
}


@router.callback_query(F.data.startswith("earn:rpr:"))
async def cb_report_reason(call: CallbackQuery, state: FSMContext) -> None:
    _, _, raw_id, code = call.data.split(":")
    task_id = int(raw_id)
    task = await DB.get_task(task_id)
    if not task:
        await call.answer("Задание уже удалено", show_alert=True)
        return
    if code == "other":
        await state.set_state(ReportState.reason)
        await state.update_data(report_task=task_id)
        await _edit(call.message, T.REPORT_OTHER)
        await call.answer()
        return
    reason = REPORT_REASONS.get(code, "Другая причина")
    await DB.add_report(task_id, call.from_user.id, reason)
    await DB.hide_task(task_id, call.from_user.id)
    await _edit(
        call.message,
        f"🚩 Жалоба на «{task['title']}» отправлена модератору.\n"
        "Задание скрыто из вашего списка.",
        report_done(task["kind"]),
    )
    await call.answer("Жалоба отправлена")


@router.callback_query(F.data.startswith("earn:hide:"))
async def cb_hide_task(call: CallbackQuery) -> None:
    task_id = int(call.data.split(":")[2])
    task = await DB.get_task(task_id)
    if not task:
        await call.answer("Задание уже удалено", show_alert=True)
        return
    await DB.hide_task(task_id, call.from_user.id)
    await _edit(
        call.message,
        f"🙈 Задание «{task['title']}» скрыто из вашего списка.",
        report_done(task["kind"]),
    )
    await call.answer(T.TASK_HIDDEN)


@router.message(ReportState.reason)
async def process_report_reason(message: Message, state: FSMContext) -> None:
    text = (message.text or "").strip()
    if not text or text in {"/cancel", "отмена"}:
        await state.clear()
        await message.answer("Жалоба отменена.")
        return
    data = await state.get_data()
    task_id = int(data.get("report_task") or 0)
    task = await DB.get_task(task_id) if task_id else None
    if not task:
        await state.clear()
        await message.answer("Задание уже удалено.")
        return
    await DB.add_report(task_id, message.from_user.id, text[:500])
    await DB.hide_task(task_id, message.from_user.id)
    await state.clear()
    await message.answer(T.REPORT_SENT)
