"""Раздел «Заработать»: список заданий, проверка выполнения, жалобы."""
from __future__ import annotations

import math
from typing import Any

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery, Message, ReplyParameters

from ..config import BRAND, CONFIG
from ..db import DB
from ..keyboards import back_only, tasks_footer, task_keyboard
from .. import texts as T
from ..services import tasks as task_service

router = Router()

PENDING_KINDS = {"bot", "reaction", "boost"}


def _pages(total: int) -> int:
    return max(1, math.ceil(total / CONFIG.task_page_size))


async def _render(call: CallbackQuery, kind: str, page: int) -> None:
    total = await DB.tasks_count(kind)
    pages = _pages(total)
    page = max(0, min(page, pages - 1))
    rows = await DB.available_tasks(kind, call.from_user.id, page * CONFIG.task_page_size, CONFIG.task_page_size)

    if not rows:
        await call.message.answer(
            "Пока здесь пусто 😔\nНовые задания появляются каждую минуту — загляните позже.",
            reply_markup=back_only(),
        )
        return

    for task in rows:
        text = T.TASK_CARD.format(
            icon=T.CATEGORIES[kind][0],
            title=task["title"],
            price=T.fmt(task["price"]),
            left=task["qty"] - task["done"],
            qty=task["qty"],
            cur=BRAND.currency,
        )
        try:
            await call.message.answer(text, reply_markup=task_keyboard(task["id"], task["link"], kind))
        except Exception:  # noqa: BLE001 - битая ссылка не должна ронять список
            await call.message.answer(text, reply_markup=back_only())

    await call.message.answer(
        f"Страница <b>{page + 1}</b> из <b>{pages}</b> · всего заданий: {T.fmt(total)}",
        reply_markup=tasks_footer(page, pages, kind),
    )


@router.callback_query(F.data.startswith("earn:") & ~F.data.startswith("earn:check") & ~F.data.startswith("earn:report"))
async def cb_earn(call: CallbackQuery) -> None:
    _, kind, page = call.data.split(":")
    if kind == "menu":
        counts = {k: await DB.tasks_count(k) for k in T.CATEGORIES}
        from ..keyboards import earn_menu

        await call.message.answer(f"⚡ <b>Заработок</b>\n\n{T.EARN_MENU}", reply_markup=earn_menu(counts))
        await call.answer()
        return
    try:
        await _render(call, kind, int(page))
    except ValueError:
        pass
    await call.answer()


@router.callback_query(F.data.startswith("earn:check:"))
async def cb_check(call: CallbackQuery, bot: Bot) -> None:
    task_id = int(call.data.split(":")[2])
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
            await call.message.answer(T.TASK_NOT_YET)
            await call.answer()
            return
        await DB.add_submission(task_id, call.from_user.id, price, "confirmed")
        await DB.confirm_submission(task_id, call.from_user.id)
        await task_service.pay_reward(call.from_user.id, price, "subscribe", bot)
        await call.answer("Готово!")
        await call.message.answer(T.TASK_DONE.format(price=T.fmt(price), cur=BRAND.currency))
        return

    if kind == "post":
        await DB.add_submission(task_id, call.from_user.id, price, "confirmed")
        await DB.confirm_submission(task_id, call.from_user.id)
        await task_service.pay_reward(call.from_user.id, price, "view", bot)
        await call.answer("Готово!")
        await call.message.answer(T.TASK_DONE.format(price=T.fmt(price), cur=BRAND.currency))
        return

    # боты, реакции, бусты — на подтверждение рекламодателю
    await DB.add_submission(task_id, call.from_user.id, price, "pending")
    await call.answer("Заявка отправлена")
    await call.message.answer(T.TASK_QUEUED)


@router.callback_query(F.data.startswith("earn:report:"))
async def cb_report(call: CallbackQuery) -> None:
    kind = call.data.split(":")[2]
    rows = await DB.available_tasks(kind, 0, 0, 1)
    task_id = rows[0]["id"] if rows else 0
    if task_id:
        await DB.add_report(task_id, call.from_user.id, "жалоба из списка")
        await call.answer("Жалоба отправлена модератору", show_alert=True)
    else:
        await call.answer("Список уже обновился", show_alert=True)
