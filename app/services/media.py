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


def card_path(card: str) -> Path:
    return CARDS_DIR / f"{card}.png"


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
