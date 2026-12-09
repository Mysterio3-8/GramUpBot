"""Фирменные карточки разделов: PNG из assets/brand/cards.

Карточка — обложка раздела, текст уходит подписью. Если файла нет,
сообщение всё равно отправляется обычным текстом.
"""
from __future__ import annotations

import logging
from pathlib import Path

from aiogram.types import FSInputFile, InlineKeyboardMarkup, Message, ReplyKeyboardMarkup

from ..config import ASSETS_DIR

log = logging.getLogger(__name__)
CARDS_DIR = ASSETS_DIR / "brand" / "cards"
LEVELUP_VIDEO = ASSETS_DIR / "brand" / "levelup.mp4"
LEVELUP_CARD = ASSETS_DIR / "brand" / "levelup_card.png"


def card_path(card: str) -> Path:
    return CARDS_DIR / f"{card}.png"


def _check_limit_text(level) -> str:
    if level.check_limit is None:
        return "∞"
    if level.check_limit == 0:
        return "недоступно"
    return f"до {level.check_limit:,} / день".replace(",", " ")


async def answer_card(
    target: Message,
    card: str,
    caption: str,
    reply_markup: InlineKeyboardMarkup | ReplyKeyboardMarkup | None = None,
) -> None:
    """Отправляет карточку с подписью; при любой ошибке — просто текст."""
    path = card_path(card)
    if path.exists():
        try:
            await target.answer_photo(FSInputFile(path), caption=caption, reply_markup=reply_markup)
            return
        except Exception:  # noqa: BLE001
            log.exception("card %s failed", card)
    await target.answer(caption, reply_markup=reply_markup)


async def send_levelup(bot, user_id: int, level) -> None:
    """Поздравление с новым уровнем: видео, затем картинка, затем текст."""
    from ..config import BRAND

    caption = (
        f"🎉 <b>Новый уровень: {level.icon} {level.title}</b>\n\n"
        f"Лимит чеков: <b>{_check_limit_text(level)}</b>\n"
        f"Реферальные проценты: {level.ref_topup_pct:g}% с пополнений, "
        f"{level.ref_task_pct:g}% с заданий\n\n"
        f"<i>{BRAND.name} — продвижение без бюджета</i>"
    )
    if LEVELUP_VIDEO.exists():
        try:
            await bot.send_animation(user_id, FSInputFile(LEVELUP_VIDEO), caption=caption)
            return
        except Exception:  # noqa: BLE001
            log.exception("levelup video failed")
    if LEVELUP_CARD.exists():
        try:
            await bot.send_photo(user_id, FSInputFile(LEVELUP_CARD), caption=caption)
            return
        except Exception:  # noqa: BLE001
            log.exception("levelup card failed")
    await bot.send_message(user_id, caption)
