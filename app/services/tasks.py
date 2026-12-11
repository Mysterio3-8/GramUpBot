"""Бизнес-логика заданий: проверка выполнения, начисления, реферальные проценты."""
from __future__ import annotations

import logging

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest

from ..config import BRAND, CONFIG
from ..db import DB
from ..services import levels
from ..services.media import send_levelup

log = logging.getLogger(__name__)

MEMBER_STATUSES = {"member", "administrator", "creator"}


async def add_xp(bot: Bot, user_id: int, amount: int) -> None:
    """Начислить XP и поздравить пользователя, если уровень вырос."""
    if amount <= 0:
        return
    before = await DB.get_user(user_id)
    refs = await DB.count_refs(user_id)
    old_level = levels.current_level(int(before["xp"] or 0), refs)
    await DB.add_xp(user_id, amount)
    after = await DB.get_user(user_id)
    new_level = levels.current_level(int(after["xp"] or 0), refs)
    if new_level.number > old_level.number:
        await send_levelup(bot, user_id, new_level)


async def is_subscribed(bot: Bot, chat_id: int, user_id: int) -> bool | None:
    """True/False — подписан или нет, None — проверить невозможно."""
    try:
        member = await bot.get_chat_member(chat_id=chat_id, user_id=user_id)
    except TelegramBadRequest as exc:
        log.warning("get_chat_member failed for %s: %s", chat_id, exc)
        return None
    if member.status == "restricted":
        return bool(member.is_member)
    return member.status in MEMBER_STATUSES


async def is_bot_admin(bot: Bot, chat_id: int) -> bool:
    try:
        me = await bot.me()
        member = await bot.get_chat_member(chat_id=chat_id, user_id=me.id)
    except TelegramBadRequest:
        return False
    return member.status in {"administrator", "creator"}


async def chat_title(bot: Bot, chat_id: int) -> str | None:
    try:
        chat = await bot.get_chat(chat_id)
        return chat.title or chat.username or str(chat_id)
    except TelegramBadRequest:
        return None


async def pay_reward(user_id: int, amount: int, xp_key: str | None = None, bot: Bot | None = None) -> None:
    await DB.add_balance(user_id, amount)
    if xp_key and bot is not None:
        await add_xp(bot, user_id, levels.XP_REWARDS.get(xp_key, 1))

    # реферальный процент исполнителю-пригласившему
    user = await DB.get_user(user_id)
    if not user or not user["ref_id"]:
        return
    ref_id = int(user["ref_id"])
    referrer = await DB.get_user(ref_id)
    if not referrer:
        return
    lvl = levels.current_level(int(referrer["xp"] or 0), await DB.count_refs(ref_id))
    bonus = int(amount * lvl.ref_task_pct / 100)
    if bonus > 0:
        await DB.add_balance(ref_id, bonus)
        await DB.bump_setting_int(f"ref_total:{ref_id}:task", bonus)


async def pay_referral_topup(user_id: int, stars: int) -> None:
    user = await DB.get_user(user_id)
    if not user or not user["ref_id"]:
        return
    ref_id = int(user["ref_id"])
    referrer = await DB.get_user(ref_id)
    if not referrer:
        return
    lvl = levels.current_level(int(referrer["xp"] or 0), await DB.count_refs(ref_id))
    amount = CONFIG.to_rate(stars)
    bonus = int(amount * lvl.ref_topup_pct / 100)
    if bonus > 0:
        await DB.add_balance(ref_id, bonus)
        await DB.bump_setting_int(f"ref_total:{ref_id}:topup", bonus)


async def credit_topup(user_id: int, stars: int, bot: Bot | None = None) -> int:
    amount = CONFIG.to_rate(stars)
    await DB.add_balance(user_id, amount)
    if bot is not None:
        await add_xp(bot, user_id, stars * levels.XP_REWARDS["topup_per_star"])
    else:
        await DB.add_xp(user_id, stars * levels.XP_REWARDS["topup_per_star"])
    await pay_referral_topup(user_id, stars)
    return amount


def task_link(kind: str, username: str | None, chat_id: int | None) -> str:
    if username:
        return f"https://t.me/{username.lstrip('@')}"
    return f"https://t.me/c/{str(chat_id).replace('-100', '')}"
