"""Уровневая система PR TRON.

Уровни дают лимит на создание чеков и повышенный реферальный процент.
Названия свои (космическая тема бренда), механика как у оригинала.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Level:
    number: int
    title: str
    icon: str
    xp_min: int
    xp_max: int | None       # None = без верхней границы
    refs_required: int        # альтернативное условие входа
    check_limit: int | None   # TRON в сутки, None = без лимита
    ref_topup_pct: float
    ref_task_pct: float


LEVELS: tuple[Level, ...] = (
    Level(1, "Новичок", "🌱", 0, 499, 0, 0, 10.0, 3.0),
    Level(2, "Активист", "🚀", 500, 1499, 0, 200_000, 10.0, 3.0),
    Level(3, "Мастер заданий", "🛰", 1500, 4999, 0, 500_000, 10.0, 5.0),
    Level(4, "Гуру подписок", "⚡", 5000, 9999, 0, 2_500_000, 10.0, 7.0),
    Level(5, "Мастер над монетой", "💥", 10_000, None, 0, None, 10.0, 10.0),
    Level(6, "Реферальный специалист", "🧲", 10_000, None, 100, None, 12.5, 12.5),
    Level(7, "Властелин пиара", "🌀", 10_000, None, 500, None, 15.0, 15.0),
)

XP_REWARDS = {
    "view": 1,
    "subscribe": 5,
    "reaction": 5,
    "bot": 5,
    "boost": 15,
    "referral": 25,
    "topup_per_star": 10,
}


def level_by_number(number: int) -> Level:
    for level in LEVELS:
        if level.number == number:
            return level
    return LEVELS[0]


def current_level(xp: int, refs: int = 0) -> Level:
    """Уровень по XP и числу рефералов (у 6-7 уровня условие по рефералам)."""
    if refs >= 500:
        return LEVELS[6]
    if refs >= 100:
        return LEVELS[5]
    for level in LEVELS[:5]:
        if level.xp_max is None or xp <= level.xp_max:
            if xp >= level.xp_min:
                return level
    return LEVELS[4]


def next_level(level: Level) -> Level | None:
    idx = LEVELS.index(level)
    return LEVELS[idx + 1] if idx + 1 < len(LEVELS) else None


def progress(xp: int, refs: int = 0) -> tuple[Level, int, int, str]:
    """(уровень, текущее значение, цель, подпись прогресса)."""
    level = current_level(xp, refs)
    nxt = next_level(level)
    if level.number >= 6:
        need = 500 if level.number == 6 else 0
        return level, refs, need, f"{refs}/{need} рефералов" if need else "максимум"
    if nxt and nxt.xp_max is not None:
        target = nxt.xp_min
        return level, xp, target, f"{xp}/{target} XP"
    return level, xp, xp, "максимум"


def check_limit(level: Level) -> str:
    from ..config import BRAND

    if level.check_limit is None:
        return "∞"
    if level.check_limit == 0:
        return "недоступно"
    return f"до {level.check_limit:,} {BRAND.currency}/день".replace(",", " ")


def daily_check_limit(user_row) -> int | None:
    """Лимит чеков в сутки с учётом уровня (None = без лимита)."""
    level = current_level(int(user_row["xp"] or 0), 0)
    return level.check_limit
