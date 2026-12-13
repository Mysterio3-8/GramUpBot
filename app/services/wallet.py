"""Кошелёк: единая точка списаний и отображения баланса.

У администраторов бота баланс «бесконечный»: они могут создавать задания и чеки
на любую сумму, но реальные деньги с баланса не списываются. Это нужно, чтобы
владелец мог тестировать бота и выдавать крупные задания, не пополняя счёт.

Баланс делится на две части:

- **бонусная** (`users.bonus_balance`) — стартовый бонус новичка. Его можно тратить на
  рекламу, но нельзя отправлять чеками: иначе бонус с фермы аккаунтов собирался
  бы на один счёт.
- **реальная** (`balance - bonus_balance`) — заработанное на заданиях и купленное за ⭐.
  Только её можно переводить чеками.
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


def real_balance(user) -> int:
    """Сколько TRON можно отправить чеком: баланс без стартового бонуса."""
    return max(0, int(user["balance"]) - int(user["bonus_balance"] or 0))


def can_afford_real(user_id: int, user, amount: int) -> bool:
    return unlimited(user_id) or real_balance(user) >= int(amount)


async def charge(user_id: int, amount: int) -> bool:
    """Списать сумму с баланса (бонус тратится первым). Админам — бесплатно."""
    amount = int(amount)
    if amount <= 0 or unlimited(user_id):
        return True
    return await DB.spend(user_id, amount)


async def charge_real(user_id: int, amount: int) -> bool:
    """Списать только реальные TRON — для чеков. Бонус остаётся нетронутым."""
    amount = int(amount)
    if amount <= 0 or unlimited(user_id):
        return True
    return await DB.spend(user_id, amount, real_only=True)
