"""Кошелёк: единая точка списаний и отображения баланса.

У администраторов бота баланс «бесконечный»: они могут создавать задания и чеки
на любую сумму, но реальные деньги с баланса не списываются. Это нужно, чтобы
владелец мог тестировать бота и выдавать крупные задания, не пополняя счёт.
"""
from __future__ import annotations

from ..config import CONFIG
from ..db import DB
from ..texts import fmt

INFINITE = "∞"


def unlimited(user_id: int) -> bool:
    try:
        return int(user_id) in CONFIG.admin_ids
    except (TypeError, ValueError):
        return False


def fmt_balance(user_id: int, balance: int) -> str:
    """Баланс для показа: у админа всегда ∞."""
    return INFINITE if unlimited(user_id) else fmt(int(balance))


def can_afford(user_id: int, balance: int, amount: int) -> bool:
    return unlimited(user_id) or int(balance) >= int(amount)


async def charge(user_id: int, amount: int) -> None:
    """Списать сумму с баланса. Админам баланс не уменьшаем."""
    amount = int(amount)
    if amount <= 0 or unlimited(user_id):
        return
    await DB.add_balance(user_id, -amount)
