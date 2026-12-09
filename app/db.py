"""Слой данных: SQLite через aiosqlite.

Схема повторяет предметную область PR TRON:
пользователи, задания, выполнения, чеки, пополнения, обязательные подписки.
"""
from __future__ import annotations

import time
from typing import Any, Iterable, Sequence

import aiosqlite

from .config import CONFIG

SCHEMA = """
PRAGMA journal_mode=WAL;

CREATE TABLE IF NOT EXISTS users (
    id          INTEGER PRIMARY KEY,
    username    TEXT,
    first_name  TEXT,
    balance     INTEGER NOT NULL DEFAULT 0,
    xp          INTEGER NOT NULL DEFAULT 0,
    ref_id      INTEGER,
    lang        TEXT NOT NULL DEFAULT 'ru',
    notify      INTEGER NOT NULL DEFAULT 1,
    verified    INTEGER NOT NULL DEFAULT 0,
    banned      INTEGER NOT NULL DEFAULT 0,
    created_at  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS tasks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id    INTEGER NOT NULL,
    kind        TEXT NOT NULL,           -- channel|group|post|bot|reaction|boost
    title       TEXT NOT NULL,
    link        TEXT NOT NULL,
    chat_id     INTEGER,
    price       INTEGER NOT NULL,        -- награда исполнителю
    qty         INTEGER NOT NULL,
    done        INTEGER NOT NULL DEFAULT 0,
    status      TEXT NOT NULL DEFAULT 'active', -- active|paused|finished|moderation
    auto        INTEGER NOT NULL DEFAULT 0,
    created_at  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS submissions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id     INTEGER NOT NULL,
    user_id     INTEGER NOT NULL,
    status      TEXT NOT NULL DEFAULT 'pending', -- pending|confirmed|rejected
    reward      INTEGER NOT NULL,
    created_at  INTEGER NOT NULL,
    decided_at  INTEGER,
    UNIQUE(task_id, user_id)
);

CREATE TABLE IF NOT EXISTS topups (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,
    stars       INTEGER NOT NULL,
    amount      INTEGER NOT NULL,
    status      TEXT NOT NULL DEFAULT 'pending',
    payload     TEXT,
    created_at  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS checks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id    INTEGER NOT NULL,
    amount      INTEGER NOT NULL,
    qty         INTEGER NOT NULL,
    claimed     INTEGER NOT NULL DEFAULT 0,
    per_user    INTEGER NOT NULL,
    code        TEXT UNIQUE NOT NULL,
    created_at  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS check_claims (
    check_id    INTEGER NOT NULL,
    user_id     INTEGER NOT NULL,
    claimed_at  INTEGER NOT NULL,
    PRIMARY KEY (check_id, user_id)
);

CREATE TABLE IF NOT EXISTS force_subs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id    INTEGER NOT NULL,
    chat_id     INTEGER NOT NULL,
    chat_title  TEXT,
    channels    TEXT NOT NULL DEFAULT '',
    created_at  INTEGER NOT NULL,
    UNIQUE(owner_id, chat_id)
);

CREATE TABLE IF NOT EXISTS reports (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id     INTEGER NOT NULL,
    user_id     INTEGER NOT NULL,
    reason      TEXT,
    created_at  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS grants (
    user_id    INTEGER NOT NULL,
    kind       TEXT NOT NULL,
    amount     INTEGER NOT NULL,
    created_at INTEGER NOT NULL,
    PRIMARY KEY (user_id, kind)
);

CREATE TABLE IF NOT EXISTS support_msgs (
    admin_id   INTEGER NOT NULL,
    msg_id     INTEGER NOT NULL,
    user_id    INTEGER NOT NULL,
    created_at INTEGER NOT NULL,
    PRIMARY KEY (admin_id, msg_id)
);
"""


def now() -> int:
    return int(time.time())


class Database:
    def __init__(self, path: str) -> None:
        self._path = path

    async def init(self) -> None:
        async with aiosqlite.connect(self._path) as db:
            await db.executescript(SCHEMA)
            await db.commit()

    async def _connect(self) -> aiosqlite.Connection:
        db = await aiosqlite.connect(self._path)
        db.row_factory = aiosqlite.Row
        await db.execute("PRAGMA busy_timeout=5000")
        return db

    # ---------- users ----------

    async def get_user(self, user_id: int) -> aiosqlite.Row | None:
        db = await self._connect()
        try:
            cur = await db.execute("SELECT * FROM users WHERE id=?", (user_id,))
            return await cur.fetchone()
        finally:
            await db.close()

    async def ensure_user(
        self, user_id: int, username: str | None, first_name: str | None, ref_id: int | None = None
    ) -> aiosqlite.Row:
        db = await self._connect()
        try:
            cur = await db.execute("SELECT * FROM users WHERE id=?", (user_id,))
            row = await cur.fetchone()
            if row:
                await db.execute(
                    "UPDATE users SET username=?, first_name=? WHERE id=?",
                    (username, first_name, user_id),
                )
                await db.commit()
                return row
            if ref_id == user_id:
                ref_id = None
            if ref_id is not None:
                cur = await db.execute("SELECT 1 FROM users WHERE id=?", (ref_id,))
                if not await cur.fetchone():
                    ref_id = None
            await db.execute(
                "INSERT INTO users(id, username, first_name, ref_id, balance, created_at)"
                " VALUES(?,?,?,?,?,?)",
                (user_id, username, first_name, ref_id, CONFIG.start_bonus, now()),
            )
            await db.execute(
                "INSERT OR IGNORE INTO grants(user_id, kind, amount, created_at) VALUES(?,?,?,?)",
                (user_id, "start", CONFIG.start_bonus, now()),
            )
            await db.commit()
            cur = await db.execute("SELECT * FROM users WHERE id=?", (user_id,))
            return await cur.fetchone()
        finally:
            await db.close()

    async def add_balance(self, user_id: int, amount: int) -> None:
        db = await self._connect()
        try:
            await db.execute("UPDATE users SET balance = balance + ? WHERE id=?", (amount, user_id))
            await db.commit()
        finally:
            await db.close()

    async def add_xp(self, user_id: int, amount: int) -> None:
        db = await self._connect()
        try:
            await db.execute("UPDATE users SET xp = xp + ? WHERE id=?", (amount, user_id))
            await db.commit()
        finally:
            await db.close()

    async def grant_to_all(self, kind: str, amount: int) -> int:
        """Начислить всем пользователям бонус kind один раз. Возвращает число начислений."""
        db = await self._connect()
        try:
            cur = await db.execute("SELECT id FROM users")
            ids = [int(r["id"]) for r in await cur.fetchall()]
            granted = 0
            for uid in ids:
                cur = await db.execute(
                    "INSERT OR IGNORE INTO grants(user_id, kind, amount, created_at)"
                    " VALUES(?,?,?,?)",
                    (uid, kind, amount, now()),
                )
                if cur.rowcount > 0:
                    await db.execute(
                        "UPDATE users SET balance = balance + ? WHERE id=?", (amount, uid)
                    )
                    granted += 1
            await db.commit()
            return granted
        finally:
            await db.close()

    async def set_field(self, user_id: int, field: str, value: Any) -> None:
        assert field in {"lang", "notify", "verified", "banned"}
        db = await self._connect()
        try:
            await db.execute(f"UPDATE users SET {field}=? WHERE id=?", (value, user_id))
            await db.commit()
        finally:
            await db.close()

    async def count_refs(self, user_id: int) -> int:
        db = await self._connect()
        try:
            cur = await db.execute("SELECT COUNT(*) c FROM users WHERE ref_id=?", (user_id,))
            return int((await cur.fetchone())["c"])
        finally:
            await db.close()

    async def refs_total_earned(self, user_id: int) -> int:
        """Суммарный реферальный доход (для отображения в кабинете)."""
        db = await self._connect()
        try:
            cur = await db.execute(
                "SELECT COALESCE(SUM(amount),0) s FROM settings WHERE key LIKE ?",
                (f"ref_total:{user_id}:%",),
            )
            return int((await cur.fetchone())["s"])
        finally:
            await db.close()

    # ---------- tasks ----------

    async def create_task(
        self,
        owner_id: int,
        kind: str,
        title: str,
        link: str,
        chat_id: int | None,
        price: int,
        qty: int,
        auto: int = 0,
        status: str = "active",
    ) -> int:
        db = await self._connect()
        try:
            cur = await db.execute(
                "INSERT INTO tasks(owner_id, kind, title, link, chat_id, price, qty, auto, status, created_at)"
                " VALUES(?,?,?,?,?,?,?,?,?,?)",
                (owner_id, kind, title, link, chat_id, price, qty, auto, status, now()),
            )
            await db.commit()
            return int(cur.lastrowid)
        finally:
            await db.close()

    async def get_task(self, task_id: int) -> aiosqlite.Row | None:
        db = await self._connect()
        try:
            cur = await db.execute("SELECT * FROM tasks WHERE id=?", (task_id,))
            return await cur.fetchone()
        finally:
            await db.close()

    async def tasks_count(self, kind: str) -> int:
        db = await self._connect()
        try:
            cur = await db.execute(
                "SELECT COUNT(*) c FROM tasks WHERE kind=? AND status='active' AND done < qty",
                (kind,),
            )
            return int((await cur.fetchone())["c"])
        finally:
            await db.close()

    async def available_tasks(
        self, kind: str, user_id: int, offset: int, limit: int
    ) -> list[aiosqlite.Row]:
        db = await self._connect()
        try:
            cur = await db.execute(
                """
                SELECT t.* FROM tasks t
                WHERE t.kind=? AND t.status='active' AND t.done < t.qty
                  AND NOT EXISTS (SELECT 1 FROM submissions s WHERE s.task_id=t.id AND s.user_id=?)
                  AND t.owner_id != ?
                ORDER BY t.price DESC, t.id DESC
                LIMIT ? OFFSET ?
                """,
                (kind, user_id, user_id, limit, offset),
            )
            return list(await cur.fetchall())
        finally:
            await db.close()

    async def owner_tasks(self, owner_id: int, status: str | None = None) -> list[aiosqlite.Row]:
        db = await self._connect()
        try:
            if status:
                cur = await db.execute(
                    "SELECT * FROM tasks WHERE owner_id=? AND status=? ORDER BY id DESC",
                    (owner_id, status),
                )
            else:
                cur = await db.execute(
                    "SELECT * FROM tasks WHERE owner_id=? ORDER BY id DESC", (owner_id,)
                )
            return list(await cur.fetchall())
        finally:
            await db.close()

    async def set_task_status(self, task_id: int, status: str) -> None:
        db = await self._connect()
        try:
            await db.execute("UPDATE tasks SET status=? WHERE id=?", (status, task_id))
            await db.commit()
        finally:
            await db.close()

    # ---------- submissions ----------

    async def get_submission(self, task_id: int, user_id: int) -> aiosqlite.Row | None:
        db = await self._connect()
        try:
            cur = await db.execute(
                "SELECT * FROM submissions WHERE task_id=? AND user_id=?", (task_id, user_id)
            )
            return await cur.fetchone()
        finally:
            await db.close()

    async def add_submission(self, task_id: int, user_id: int, reward: int, status: str) -> bool:
        db = await self._connect()
        try:
            cur = await db.execute(
                "INSERT OR IGNORE INTO submissions(task_id, user_id, status, reward, created_at)"
                " VALUES(?,?,?,?,?)",
                (task_id, user_id, status, reward, now()),
            )
            await db.commit()
            return cur.rowcount > 0
        finally:
            await db.close()

    async def confirm_submission(self, task_id: int, user_id: int) -> aiosqlite.Row | None:
        db = await self._connect()
        try:
            cur = await db.execute(
                "SELECT * FROM submissions WHERE task_id=? AND user_id=? AND status='pending'",
                (task_id, user_id),
            )
            row = await cur.fetchone()
            if not row:
                return None
            await db.execute(
                "UPDATE submissions SET status='confirmed', decided_at=? WHERE id=?", (now(), row["id"])
            )
            await db.execute("UPDATE tasks SET done = done + 1 WHERE id=?", (task_id,))
            await db.commit()
            return row
        finally:
            await db.close()

    async def pending_submissions(self, owner_id: int, kind: str) -> list[aiosqlite.Row]:
        db = await self._connect()
        try:
            cur = await db.execute(
                """
                SELECT s.*, t.title, t.kind FROM submissions s
                JOIN tasks t ON t.id = s.task_id
                WHERE t.owner_id=? AND t.kind=? AND s.status='pending'
                ORDER BY s.id DESC LIMIT 50
                """,
                (owner_id, kind),
            )
            return list(await cur.fetchall())
        finally:
            await db.close()

    # ---------- topups ----------

    async def create_topup(self, user_id: int, stars: int, amount: int, payload: str) -> int:
        db = await self._connect()
        try:
            cur = await db.execute(
                "INSERT INTO topups(user_id, stars, amount, payload, created_at) VALUES(?,?,?,?,?)",
                (user_id, stars, amount, payload, now()),
            )
            await db.commit()
            return int(cur.lastrowid)
        finally:
            await db.close()

    async def complete_topup(self, payload: str) -> aiosqlite.Row | None:
        db = await self._connect()
        try:
            cur = await db.execute(
                "SELECT * FROM topups WHERE payload=? AND status='pending'", (payload,)
            )
            row = await cur.fetchone()
            if not row:
                return None
            await db.execute("UPDATE topups SET status='paid' WHERE id=?", (row["id"],))
            await db.execute(
                "UPDATE users SET balance = balance + ? WHERE id=?", (row["amount"], row["user_id"])
            )
            await db.commit()
            return row
        finally:
            await db.close()

    # ---------- checks ----------

    async def create_check(
        self, owner_id: int, amount: int, qty: int, per_user: int, code: str
    ) -> int:
        db = await self._connect()
        try:
            cur = await db.execute(
                "INSERT INTO checks(owner_id, amount, qty, per_user, code, created_at)"
                " VALUES(?,?,?,?,?,?)",
                (owner_id, amount, qty, per_user, code, now()),
            )
            await db.commit()
            return int(cur.lastrowid)
        finally:
            await db.close()

    async def checks_sum_today(self, owner_id: int) -> int:
        """Сумма чеков, созданных владельцем за последние сутки."""
        db = await self._connect()
        try:
            cur = await db.execute(
                "SELECT COALESCE(SUM(amount),0) FROM checks WHERE owner_id=? AND created_at>=?",
                (owner_id, now() - 86_400),
            )
            row = await cur.fetchone()
            return int(row[0] or 0)
        finally:
            await db.close()

    async def get_check_by_code(self, code: str) -> aiosqlite.Row | None:
        db = await self._connect()
        try:
            cur = await db.execute("SELECT * FROM checks WHERE code=?", (code,))
            return await cur.fetchone()
        finally:
            await db.close()

    async def claim_check(self, code: str, user_id: int) -> tuple[str, int]:
        """Возвращает (статус, сумма). status: ok|empty|already|missing"""
        db = await self._connect()
        try:
            db.row_factory = aiosqlite.Row
            cur = await db.execute("SELECT * FROM checks WHERE code=?", (code,))
            check = await cur.fetchone()
            if not check:
                return "missing", 0
            cur = await db.execute(
                "SELECT 1 FROM check_claims WHERE check_id=? AND user_id=?", (check["id"], user_id)
            )
            if await cur.fetchone():
                return "already", 0
            if check["claimed"] >= check["qty"]:
                return "empty", 0
            await db.execute(
                "INSERT INTO check_claims(check_id, user_id, claimed_at) VALUES(?,?,?)",
                (check["id"], user_id, now()),
            )
            await db.execute("UPDATE checks SET claimed = claimed + 1 WHERE id=?", (check["id"],))
            await db.execute(
                "UPDATE users SET balance = balance + ? WHERE id=?", (check["per_user"], user_id)
            )
            await db.commit()
            return "ok", int(check["per_user"])
        finally:
            await db.close()

    # ---------- force sub ----------

    async def upsert_force_sub(self, owner_id: int, chat_id: int, title: str) -> None:
        db = await self._connect()
        try:
            await db.execute(
                "INSERT INTO force_subs(owner_id, chat_id, chat_title, created_at) VALUES(?,?,?,?)"
                " ON CONFLICT(owner_id, chat_id) DO UPDATE SET chat_title=excluded.chat_title",
                (owner_id, chat_id, title, now()),
            )
            await db.commit()
        finally:
            await db.close()

    async def get_force_sub(self, owner_id: int, chat_id: int) -> aiosqlite.Row | None:
        db = await self._connect()
        try:
            cur = await db.execute(
                "SELECT * FROM force_subs WHERE owner_id=? AND chat_id=?", (owner_id, chat_id)
            )
            return await cur.fetchone()
        finally:
            await db.close()

    async def list_force_subs(self, owner_id: int) -> list[aiosqlite.Row]:
        db = await self._connect()
        try:
            cur = await db.execute(
                "SELECT * FROM force_subs WHERE owner_id=? ORDER BY id DESC", (owner_id,)
            )
            return list(await cur.fetchall())
        finally:
            await db.close()

    async def set_force_channels(self, owner_id: int, chat_id: int, channels: str) -> None:
        db = await self._connect()
        try:
            await db.execute(
                "UPDATE force_subs SET channels=? WHERE owner_id=? AND chat_id=?",
                (channels, owner_id, chat_id),
            )
            await db.commit()
        finally:
            await db.close()

    # ---------- reports / settings / stats ----------

    async def add_report(self, task_id: int, user_id: int, reason: str) -> None:
        db = await self._connect()
        try:
            await db.execute(
                "INSERT INTO reports(task_id, user_id, reason, created_at) VALUES(?,?,?,?)",
                (task_id, user_id, reason, now()),
            )
            await db.commit()
        finally:
            await db.close()

    async def set_setting(self, key: str, value: str) -> None:
        db = await self._connect()
        try:
            await db.execute(
                "INSERT INTO settings(key, value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value),
            )
            await db.commit()
        finally:
            await db.close()

    async def get_setting(self, key: str) -> str | None:
        db = await self._connect()
        try:
            cur = await db.execute("SELECT value FROM settings WHERE key=?", (key,))
            row = await cur.fetchone()
            return row["value"] if row else None
        finally:
            await db.close()

    async def settings_prefix(self, prefix: str) -> list[aiosqlite.Row]:
        """Все настройки с ключом, начинающимся на prefix."""
        db = await self._connect()
        try:
            cur = await db.execute(
                "SELECT key, value FROM settings WHERE key LIKE ? ORDER BY key",
                (prefix.replace("%", "") + "%",),
            )
            return list(await cur.fetchall())
        finally:
            await db.close()

    async def bump_setting_int(self, key: str, delta: int) -> None:
        db = await self._connect()
        try:
            cur = await db.execute("SELECT value FROM settings WHERE key=?", (key,))
            row = await cur.fetchone()
            current = int(row["value"]) if row else 0
            await db.execute(
                "INSERT INTO settings(key, value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, str(current + delta)),
            )
            await db.commit()
        finally:
            await db.close()

    # ---------- поддержка ----------

    async def save_support_msg(self, admin_id: int, msg_id: int, user_id: int) -> None:
        db = await self._connect()
        try:
            await db.execute(
                "INSERT OR REPLACE INTO support_msgs(admin_id, msg_id, user_id, created_at)"
                " VALUES(?,?,?,?)",
                (admin_id, msg_id, user_id, now()),
            )
            await db.commit()
        finally:
            await db.close()

    async def support_user(self, admin_id: int, msg_id: int) -> int | None:
        db = await self._connect()
        try:
            cur = await db.execute(
                "SELECT user_id FROM support_msgs WHERE admin_id=? AND msg_id=?",
                (admin_id, msg_id),
            )
            row = await cur.fetchone()
            return int(row["user_id"]) if row else None
        finally:
            await db.close()

    async def stats(self) -> dict[str, int]:
        db = await self._connect()
        try:
            out: dict[str, int] = {}
            for key, sql in {
                "users": "SELECT COUNT(*) c FROM users",
                "tasks": "SELECT COUNT(*) c FROM tasks",
                "done": "SELECT COALESCE(SUM(done),0) c FROM tasks",
                "checks": "SELECT COUNT(*) c FROM checks",
            }.items():
                cur = await db.execute(sql)
                out[key] = int((await cur.fetchone())["c"])
            return out
        finally:
            await db.close()

    async def all_user_ids(self) -> list[int]:
        db = await self._connect()
        try:
            cur = await db.execute("SELECT id FROM users")
            return [int(r["id"]) for r in await cur.fetchall()]
        finally:
            await db.close()


DB = Database(str(CONFIG.db_path))
