"""Семидневное удержание только для новых подтверждений подписок."""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass

import aiosqlite
from aiogram import Bot, Router
from aiogram.exceptions import TelegramAPIError, TelegramRetryAfter
from aiogram.types import ChatMemberUpdated

from ..config import BRAND, CONFIG
from ..db import DB, Database, now
from . import levels
from .media import send_levelup

log = logging.getLogger(__name__)
router = Router()
ACTIVE = {"member", "administrator", "creator"}
INTERVAL = 300
BATCH = 100
RETRY = 3_600
DAY = 86_400


def member_state(member) -> bool | None:
    if member.status in ACTIVE:
        return True
    if member.status == "restricted":
        # Ограниченный пользователь всё ещё может оставаться в группе.
        return True if member.is_member else None
    if member.status == "left":
        return False
    # Бан или неизвестный ответ не доказывают добровольную отписку.
    return None


@dataclass(frozen=True)
class Award:
    status: str
    amount: int = 0
    level: levels.Level | None = None


async def award_subscription(task_id: int, user_id: int, checked_chat_id: int, *, db: Database = DB) -> Award:
    """Одна транзакция: подтверждение задания, награда и запись для проверки."""
    conn = await db._connect()
    try:
        await conn.execute("BEGIN IMMEDIATE")
        at = now()
        task = await (await conn.execute(
            "SELECT * FROM tasks WHERE id=? AND kind IN ('channel','group') AND status='active' "
            "AND done<qty AND owner_id!=? AND chat_id=?",
            (task_id, user_id, checked_chat_id),
        )).fetchone()
        user = await (await conn.execute("SELECT * FROM users WHERE id=? AND banned=0", (user_id,))).fetchone()
        if not task or not user or task["price"] <= 0:
            return Award("unavailable")
        blocked = await (await conn.execute(
            "SELECT 1 FROM subscription_retention WHERE user_id=? AND chat_id=? "
            "AND state='revoked' AND block_until>?",
            (user_id, checked_chat_id, at),
        )).fetchone()
        if blocked:
            return Award("blocked")
        reward = int(task["price"])
        add = await conn.execute(
            "INSERT OR IGNORE INTO submissions(task_id,user_id,status,reward,created_at,decided_at) "
            "VALUES(?,?,'confirmed',?,?,?)",
            (task_id, user_id, reward, at, at),
        )
        if add.rowcount != 1:
            return Award("duplicate")
        refs = await _ref_count(conn, user_id)
        xp = levels.XP_REWARDS["subscribe"]
        before = levels.current_level(int(user["xp"]), refs)
        after = levels.current_level(int(user["xp"]) + xp, refs)
        await conn.execute("UPDATE users SET balance=balance+?,xp=xp+? WHERE id=?", (reward, xp, user_id))
        await conn.execute("UPDATE tasks SET done=done+1 WHERE id=?", (task_id,))
        ref_id = user["ref_id"] if user["ref_id"] != user_id else None
        ref_reward = 0
        if ref_id:
            ref = await (await conn.execute("SELECT xp FROM users WHERE id=?", (ref_id,))).fetchone()
            if ref:
                ref_level = levels.current_level(int(ref["xp"]), await _ref_count(conn, ref_id))
                ref_reward = int(reward * ref_level.ref_task_pct / 100)
                if ref_reward > 0:
                    await conn.execute("UPDATE users SET balance=balance+? WHERE id=?", (ref_reward, ref_id))
                    await _change_ref_total(conn, ref_id, ref_reward)
        hold = max(CONFIG.subscribe_hold_days, 1) * DAY
        await conn.execute(
            "INSERT INTO subscription_retention (submission_id,task_id,user_id,chat_id,starts_at,expires_at,"
            "next_check_at,reward,xp,ref_id,ref_reward) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (add.lastrowid, task_id, user_id, checked_chat_id, at, at + hold, at + RETRY,
             reward, xp, ref_id, ref_reward),
        )
        await conn.commit()
        return Award("awarded", reward, after if after.number > before.number else None)
    finally:
        await conn.close()


async def _ref_count(conn: aiosqlite.Connection, user_id: int) -> int:
    row = await (await conn.execute("SELECT count(*) FROM users WHERE ref_id=?", (user_id,))).fetchone()
    return int(row[0])


async def _change_ref_total(conn: aiosqlite.Connection, user_id: int, delta: int) -> None:
    await conn.execute(
        "INSERT INTO settings (key,value) VALUES (?,?) ON CONFLICT(key) DO UPDATE "
        "SET value=MAX(CAST(settings.value AS INTEGER)+?,0)",
        (f"ref_total:{user_id}:task", str(max(0, delta)), delta),
    )


async def _recover(conn: aiosqlite.Connection, user_id: int, amount: int, xp: int = 0) -> int:
    row = await (await conn.execute(
        "SELECT MAX(balance - bonus_balance, 0) FROM users WHERE id=?", (user_id,)
    )).fetchone()
    debit = min(amount, int(row[0])) if row else 0
    await conn.execute(
        "UPDATE users SET balance=balance-?, xp=MAX(xp-?,0) WHERE id=?", (debit, xp, user_id)
    )
    return debit


async def revoke_for_observed_leave(
    user_id: int, chat_id: int, observed_at: int, *, notify: Bot | None = None, db: Database = DB,
) -> int:
    """Возвращает только доказанные ранние отписки; повторное событие безвредно."""
    conn = await db._connect()
    revocations = []
    try:
        await conn.execute("BEGIN IMMEDIATE")
        rows = list(await (await conn.execute(
            "SELECT * FROM subscription_retention WHERE user_id=? AND chat_id=? "
            "AND state='held' AND starts_at<=? AND expires_at>?",
            (user_id, chat_id, observed_at, observed_at),
        )).fetchall())
        for row in rows:
            debit = await _recover(conn, user_id, row["reward"], row["xp"])
            ref_debit = 0
            if row["ref_id"] and row["ref_reward"]:
                ref_debit = await _recover(conn, row["ref_id"], row["ref_reward"])
                if ref_debit:
                    await _change_ref_total(conn, row["ref_id"], -ref_debit)
            await conn.execute(
                "UPDATE subscription_retention SET state='revoked', revoked_at=?, block_until=?, "
                "recovered=?, ref_recovered=? WHERE submission_id=?",
                (observed_at, now() + DAY * max(CONFIG.subscribe_hold_days, 1),
                 debit, ref_debit, row["submission_id"]),
            )
            await conn.execute("UPDATE submissions SET status='revoked',decided_at=? WHERE id=?",
                               (observed_at, row["submission_id"]))
            await conn.execute("UPDATE tasks SET done=MAX(0,done-1) WHERE id=?", (row["task_id"],))
            revocations.append(debit)
        await conn.commit()
    finally:
        await conn.close()
    if revocations and notify is not None:
        try:
            await notify.send_message(
                user_id,
                f"Награда за подписку отменена: вы вышли до окончания срока. "
                f"Списано {sum(revocations)} {BRAND.currency}. "
                f"Задания этого канала или группы временно недоступны.",
            )
        except TelegramAPIError:
            pass
    return len(revocations)


@router.chat_member()
async def track_member_leave(event: ChatMemberUpdated, bot: Bot) -> None:
    member = event.new_chat_member
    if event.from_user.id == member.user.id and member.status == "left" and member_state(event.old_chat_member):
        await revoke_for_observed_leave(member.user.id, event.chat.id, int(event.date.timestamp()), notify=bot)


async def _finish_or_recheck(submission_id: int, next_at: int, *, db: Database) -> None:
    conn = await db._connect()
    try:
        await conn.execute(
            "UPDATE subscription_retention SET next_check_at=? WHERE submission_id=? AND state='held'",
            (next_at, submission_id),
        )
        await conn.commit()
    finally:
        await conn.close()


async def check_subscriptions(bot: Bot, *, db: Database = DB) -> None:
    """Проверка пропущенных обновлений. Нет прав/ответа — не списываем."""
    start = now()
    conn = await db._connect()
    try:
        # Дату после истечения не используем как доказательство. Оставляем сутки
        # для задержавшихся событий Telegram, где есть точное время отписки.
        await conn.execute(
            "UPDATE subscription_retention SET state='kept' WHERE state='held' AND expires_at<=?",
            (start - DAY,),
        )
        await conn.commit()
        rows = list(await (await conn.execute(
            "SELECT * FROM subscription_retention WHERE state='held' AND next_check_at<=? "
            "AND expires_at>? ORDER BY next_check_at,submission_id LIMIT ?",
            (start, start, BATCH),
        )).fetchall())
    finally:
        await conn.close()
    me = bot.id
    admins = {}
    for row in rows:
        chat_id, user_id = row["chat_id"], row["user_id"]
        try:
            if chat_id not in admins:
                own = await bot.get_chat_member(chat_id, me)
                admins[chat_id] = own.status in {"administrator", "creator"}
            if admins[chat_id]:
                state = member_state(await bot.get_chat_member(chat_id, user_id))
                if state is False:
                    await revoke_for_observed_leave(user_id, chat_id, now(), notify=bot, db=db)
        except TelegramRetryAfter as exc:
            await _finish_or_recheck(row["submission_id"], now() + max(RETRY, exc.retry_after), db=db)
            return
        except TelegramAPIError:
            admins[chat_id] = False
        await _finish_or_recheck(row["submission_id"], now() + RETRY, db=db)


async def run_worker(bot: Bot) -> None:
    while True:
        try:
            await check_subscriptions(bot)
        except Exception:
            log.exception("Не удалось выполнить проверку удержания подписок")
        await asyncio.sleep(INTERVAL)


async def maybe_send_levelup(bot: Bot, user_id: int, award: Award) -> None:
    if award.level is not None:
        await send_levelup(bot, user_id, award.level)
