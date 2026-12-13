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
    bonus_balance INTEGER NOT NULL DEFAULT 0,  -- бесплатная часть баланса (стартовый бонус)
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
    status      TEXT NOT NULL DEFAULT 'pending', -- pending|confirmed|rejected|revoked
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
    autodelete_sec INTEGER NOT NULL DEFAULT 0,
    hide_links  INTEGER NOT NULL DEFAULT 0,
    ephemeral   INTEGER NOT NULL DEFAULT 0,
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

CREATE TABLE IF NOT EXISTS hidden_tasks (
    task_id     INTEGER NOT NULL,
    user_id     INTEGER NOT NULL,
    created_at  INTEGER NOT NULL,
    PRIMARY KEY (task_id, user_id)
);

CREATE TABLE IF NOT EXISTS subscription_retention (
    submission_id INTEGER PRIMARY KEY,
    task_id       INTEGER NOT NULL,
    user_id       INTEGER NOT NULL,
    chat_id       INTEGER NOT NULL,
    starts_at     INTEGER NOT NULL,
    expires_at    INTEGER NOT NULL,
    next_check_at INTEGER NOT NULL,
    state         TEXT NOT NULL DEFAULT 'held',
    reward        INTEGER NOT NULL,
    xp            INTEGER NOT NULL,
    ref_id        INTEGER,
    ref_reward    INTEGER NOT NULL DEFAULT 0,
    revoked_at    INTEGER,
    block_until   INTEGER,
    recovered     INTEGER NOT NULL DEFAULT 0,
    ref_recovered INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_subscription_due ON subscription_retention(state, next_check_at);
CREATE INDEX IF NOT EXISTS idx_subscription_user_chat ON subscription_retention(user_id, chat_id, state);

CREATE TABLE IF NOT EXISTS chat_langs (
    chat_id    INTEGER PRIMARY KEY,
    lang       TEXT NOT NULL,
    updated_at INTEGER NOT NULL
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

-- ---------- веб-админка ----------
CREATE TABLE IF NOT EXISTS web_login_codes (
    code_hash  TEXT PRIMARY KEY,
    user_id    INTEGER,
    ip         TEXT,
    ua         TEXT,
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    approved_at INTEGER
);

CREATE TABLE IF NOT EXISTS web_sessions (
    token_hash TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL,
    csrf       TEXT NOT NULL,
    ip         TEXT,
    ua         TEXT,
    created_at INTEGER NOT NULL,
    last_seen  INTEGER NOT NULL,
    expires_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS web_audit (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    actor_id   INTEGER,
    action     TEXT NOT NULL,
    target     TEXT,
    detail     TEXT,
    ip         TEXT,
    ua         TEXT,
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS support_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL,
    direction  TEXT NOT NULL,           -- in | out
    admin_id   INTEGER,
    text       TEXT NOT NULL,
    created_at INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_support_log_user ON support_log(user_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_web_audit_time ON web_audit(id DESC);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON web_sessions(user_id);
"""


def now() -> int:
    return int(time.time())


class Database:
    def __init__(self, path: str) -> None:
        self._path = path

    async def init(self) -> None:
        async with aiosqlite.connect(self._path) as db:
            await db.executescript(SCHEMA)
            await db.execute("PRAGMA busy_timeout=5000")
            await db.execute("BEGIN IMMEDIATE")
            # The historical total lacks spend provenance. Do not relabel old money.
            await self._migrate(db)

    @staticmethod
    async def _migrate(db: aiosqlite.Connection) -> None:
        """Догоняющие миграции для баз, созданных до появления новых колонок."""
        cur = await db.execute("PRAGMA table_info(users)")
        cols = {str(row[1]) for row in await cur.fetchall()}
        if "bonus_balance" not in cols:
            await db.execute(
                "ALTER TABLE users ADD COLUMN bonus_balance INTEGER NOT NULL DEFAULT 0"
            )
            # Бэкфилл нужен только один раз — в момент добавления колонки.
            # Если запускать его при каждом старте, потраченный бонус (0) снова
            # пометил бы заработанные TRON как бесплатные и заблокировал чеки.
            cur = await db.execute(
                "SELECT u.id, u.balance, g.amount FROM users u"
                " JOIN grants g ON g.user_id=u.id AND g.kind='start'"
            )
            for user_id, balance, amount in await cur.fetchall():
                await db.execute(
                    "UPDATE users SET bonus_balance=? WHERE id=?",
                    (min(int(balance), int(amount)), int(user_id)),
                )
        cur = await db.execute("PRAGMA table_info(force_subs)")
        fcols = {str(row[1]) for row in await cur.fetchall()}
        for name, ddl in (
            ("autodelete_sec", "INTEGER NOT NULL DEFAULT 0"),
            ("hide_links", "INTEGER NOT NULL DEFAULT 0"),
            ("ephemeral", "INTEGER NOT NULL DEFAULT 0"),
        ):
            if name not in fcols:
                await db.execute(f"ALTER TABLE force_subs ADD COLUMN {name} {ddl}")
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
            await db.execute("BEGIN IMMEDIATE")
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
                "INSERT INTO users(id, username, first_name, ref_id, balance, bonus_balance, created_at)"
                " VALUES(?,?,?,?,?,?,?)",
                (user_id, username, first_name, ref_id, CONFIG.start_bonus, CONFIG.start_bonus, now()),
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
            await db.execute(
                "UPDATE users SET balance=balance+?, bonus_balance=MIN(bonus_balance, MAX(balance+?,0)) WHERE id=?",
                (amount, amount, user_id),
            )
            await db.commit()
        finally:
            await db.close()

    async def spend(self, user_id: int, amount: int, *, real_only: bool = False) -> bool:
        """Списать сумму с баланса.

        `real_only=True` — только «реальные» TRON (заработанные или купленные),
        стартовый бонус не трогаем: так его нельзя перевести чеком на другой
        аккаунт. Возвращает False, если денег не хватает.
        """
        amount = int(amount)
        if amount <= 0:
            return True
        db = await self._connect()
        try:
            cur = await db.execute("SELECT balance, bonus_balance FROM users WHERE id=?", (user_id,))
            row = await cur.fetchone()
            if not row:
                return False
            balance = int(row["balance"])
            bonus = int(row["bonus_balance"] or 0)
            available = balance - bonus if real_only else balance
            if available < amount:
                return False
            new_balance = balance - amount
            new_bonus = bonus if real_only else max(0, bonus - amount)
            await db.execute(
                "UPDATE users SET balance=?, bonus_balance=? WHERE id=?",
                (new_balance, min(new_bonus, new_balance), user_id),
            )
            await db.commit()
            return True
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
                        "UPDATE users SET balance=balance+?, bonus_balance=bonus_balance+? WHERE id=?",
                        (amount, amount if kind == "start" else 0, uid),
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
                "SELECT COALESCE(SUM(CAST(value AS INTEGER)),0) s FROM settings WHERE key LIKE ?",
                (f"ref_total:{user_id}:%",),
            )
            return int((await cur.fetchone())["s"])
        finally:
            await db.close()

    async def refs_earned_by_type(self, user_id: int) -> tuple[int, int]:
        """(заработано с пополнений, заработано с заданий)."""
        db = await self._connect()
        try:
            cur = await db.execute(
                "SELECT key, value FROM settings WHERE key LIKE ?",
                (f"ref_total:{user_id}:%",),
            )
            topup = 0
            task = 0
            for row in await cur.fetchall():
                suffix = str(row["key"]).rsplit(":", 1)[-1]
                if suffix == "topup":
                    topup += int(row["value"] or 0)
                elif suffix == "task":
                    task += int(row["value"] or 0)
            return topup, task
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

    async def create_funded_task(
        self, owner_id: int, kind: str, title: str, link: str, chat_id: int | None,
        price: int, qty: int, amount: int, *, auto: int = 0, unlimited: bool = False,
    ) -> int | None:
        """Reserve the campaign total and create the task in the same transaction."""
        if min(price, qty, amount) <= 0 or amount > 2**63 - 1:
            return None
        db = await self._connect()
        try:
            await db.execute("BEGIN IMMEDIATE")
            if auto:
                existing = await (await db.execute(
                    "SELECT id FROM tasks WHERE auto=1 AND kind=? AND chat_id=? AND link=?",
                    (kind, chat_id, link),
                )).fetchone()
                if existing:
                    return int(existing["id"])
            cur = await db.execute("SELECT balance, banned FROM users WHERE id=?", (owner_id,))
            owner = await cur.fetchone()
            if not owner or owner["banned"] or (not unlimited and owner["balance"] < amount):
                return None
            if not unlimited:
                await db.execute(
                    "UPDATE users SET balance=balance-?, bonus_balance=MAX(bonus_balance-?,0) WHERE id=?",
                    (amount, amount, owner_id),
                )
            cur = await db.execute(
                "INSERT INTO tasks(owner_id,kind,title,link,chat_id,price,qty,auto,created_at)"
                " VALUES(?,?,?,?,?,?,?,?,?)",
                (owner_id, kind, title, link, chat_id, price, qty, auto, now()),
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

    async def tasks_count(self, kind: str, user_id: int = 0) -> int:
        """Сколько заданий реально доступно этому пользователю (как в available_tasks)."""
        db = await self._connect()
        try:
            cur = await db.execute(
                """
                SELECT COUNT(*) c FROM tasks t
                WHERE t.kind=? AND t.status='active' AND t.done < t.qty
                  AND NOT EXISTS (SELECT 1 FROM submissions s WHERE s.task_id=t.id AND s.user_id=?)
                  AND NOT EXISTS (SELECT 1 FROM hidden_tasks h WHERE h.task_id=t.id AND h.user_id=?)
                  AND t.owner_id != ?
                  AND NOT EXISTS (
                      SELECT 1 FROM subscription_retention h
                      WHERE h.user_id=? AND h.chat_id=t.chat_id
                        AND t.kind IN ('channel','group') AND h.state='revoked' AND h.block_until>?
                  )
                """,
                (kind, user_id, user_id, user_id, user_id, now()),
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
                  AND NOT EXISTS (SELECT 1 FROM hidden_tasks h WHERE h.task_id=t.id AND h.user_id=?)
                  AND t.owner_id != ?
                  AND NOT EXISTS (
                      SELECT 1 FROM subscription_retention h
                      WHERE h.user_id=? AND h.chat_id=t.chat_id
                        AND t.kind IN ('channel','group') AND h.state='revoked' AND h.block_until>?
                  )
                ORDER BY t.price DESC, t.id DESC
                LIMIT ? OFFSET ?
                """,
                (kind, user_id, user_id, user_id, user_id, now(), limit, offset),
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

    async def complete_topup(self, payload: str, *, user_id: int, stars: int) -> dict | None:
        db = await self._connect()
        try:
            await db.execute("BEGIN IMMEDIATE")
            cur = await db.execute(
                "SELECT * FROM topups WHERE payload=? AND user_id=? AND stars=? AND status='pending'",
                (payload, user_id, stars),
            )
            row = await cur.fetchone()
            if not row:
                return None
            await db.execute("UPDATE topups SET status='paid' WHERE id=?", (row["id"],))
            await db.execute(
                "UPDATE users SET balance=balance+? WHERE id=?", (row["amount"], user_id)
            )
            cur = await db.execute("SELECT ref_id FROM users WHERE id=?", (user_id,))
            user = await cur.fetchone()
            ref_id = int(user["ref_id"] or 0) if user else 0
            credited_ref = None
            if ref_id and ref_id != user_id:
                cur = await db.execute(
                    "INSERT OR IGNORE INTO settings(key,value) VALUES(?, '1')",
                    (f"ref_first_topup:{user_id}",),
                )
                if cur.rowcount and CONFIG.referral_bonus > 0:
                    await db.execute("UPDATE users SET balance=balance+? WHERE id=?", (CONFIG.referral_bonus, ref_id))
                    await db.execute(
                        "INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE"
                        " SET value=CAST(settings.value AS INTEGER)+CAST(excluded.value AS INTEGER)",
                        (f"ref_total:{ref_id}:first_topup", str(CONFIG.referral_bonus)),
                    )
                    credited_ref = ref_id
            await db.commit()
            return {**dict(row), "credited_ref": credited_ref}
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

    async def create_funded_check(
        self, owner_id: int, amount: int, qty: int, per_user: int, code: str, *,
        limit: int | None = None, unlimited: bool = False,
    ) -> int | None:
        """Check verification, quota and unrestricted balance at the write boundary."""
        if not (1_000 <= amount <= 2**63 - 1 and 1 <= qty <= 1000 and 1 <= per_user == amount // qty):
            return None
        db = await self._connect()
        try:
            await db.execute("BEGIN IMMEDIATE")
            cur = await db.execute("SELECT balance, bonus_balance, verified, banned FROM users WHERE id=?", (owner_id,))
            owner = await cur.fetchone()
            if not owner or not owner["verified"] or owner["banned"]:
                return None
            if not unlimited:
                if owner["balance"] - owner["bonus_balance"] < amount:
                    return None
                if limit is not None:
                    cur = await db.execute(
                        "SELECT COALESCE(SUM(amount),0) FROM checks WHERE owner_id=? AND created_at>=?",
                        (owner_id, now() - 86_400),
                    )
                    if int((await cur.fetchone())[0]) + amount > limit:
                        return None
                await db.execute("UPDATE users SET balance=balance-? WHERE id=?", (amount, owner_id))
            cur = await db.execute(
                "INSERT INTO checks(owner_id,amount,qty,per_user,code,created_at) VALUES(?,?,?,?,?,?)",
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
            await db.execute("BEGIN IMMEDIATE")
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

    async def get_force_sub_by_chat(self, chat_id: int) -> aiosqlite.Row | None:
        db = await self._connect()
        try:
            cur = await db.execute(
                "SELECT * FROM force_subs WHERE chat_id=? ORDER BY id LIMIT 1", (chat_id,)
            )
            return await cur.fetchone()
        finally:
            await db.close()

    async def all_force_subs(self) -> list[aiosqlite.Row]:
        db = await self._connect()
        try:
            cur = await db.execute(
                "SELECT * FROM force_subs WHERE id IN"
                " (SELECT MIN(id) FROM force_subs WHERE chat_id < 0 GROUP BY chat_id)"
                " ORDER BY id DESC"
            )
            return list(await cur.fetchall())
        finally:
            await db.close()

    async def set_chat_lang(self, chat_id: int, lang: str) -> None:
        db = await self._connect()
        try:
            await db.execute(
                "INSERT INTO chat_langs(chat_id, lang, updated_at) VALUES(?,?,?)"
                " ON CONFLICT(chat_id) DO UPDATE SET lang=excluded.lang, updated_at=excluded.updated_at",
                (chat_id, lang, now()),
            )
            await db.commit()
        finally:
            await db.close()

    async def get_chat_lang(self, chat_id: int) -> str | None:
        db = await self._connect()
        try:
            cur = await db.execute("SELECT lang FROM chat_langs WHERE chat_id=?", (chat_id,))
            row = await cur.fetchone()
            return row["lang"] if row else None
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

    async def set_force_setting(self, chat_id: int, field: str, value: int) -> None:
        if field not in {"autodelete_sec", "hide_links", "ephemeral"}:
            raise ValueError(field)
        db = await self._connect()
        try:
            await db.execute(
                f"UPDATE force_subs SET {field}=? WHERE chat_id=?",
                (int(value), chat_id),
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

    async def hide_task(self, task_id: int, user_id: int) -> None:
        db = await self._connect()
        try:
            await db.execute(
                "INSERT OR IGNORE INTO hidden_tasks(task_id, user_id, created_at) VALUES(?,?,?)",
                (task_id, user_id, now()),
            )
            await db.commit()
        finally:
            await db.close()

    async def has_recent_subscriptions(self, user_id: int, days: int = 7) -> bool:
        """Были ли у пользователя подтверждённые задания-подписки за последние N дней."""
        db = await self._connect()
        try:
            cur = await db.execute(
                """
                SELECT 1 FROM submissions s
                JOIN tasks t ON t.id = s.task_id
                WHERE s.user_id=? AND s.status='confirmed'
                  AND t.kind IN ('channel', 'group')
                  AND s.created_at >= ?
                LIMIT 1
                """,
                (user_id, now() - days * 86400),
            )
            return await cur.fetchone() is not None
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
                "users_today": "SELECT COUNT(*) c FROM users WHERE created_at >= strftime('%s','now','start of day')",
                "tasks": "SELECT COUNT(*) c FROM tasks",
                "done": "SELECT COALESCE(SUM(done),0) c FROM tasks",
                "channel_done": "SELECT COALESCE(SUM(done),0) c FROM tasks WHERE kind='channel'",
                "group_done": "SELECT COALESCE(SUM(done),0) c FROM tasks WHERE kind='group'",
                "post_done": "SELECT COALESCE(SUM(done),0) c FROM tasks WHERE kind='post'",
                "reaction_done": "SELECT COALESCE(SUM(done),0) c FROM tasks WHERE kind='reaction'",
                "bot_done": "SELECT COALESCE(SUM(done),0) c FROM tasks WHERE kind='bot'",
                "boost_done": "SELECT COALESCE(SUM(done),0) c FROM tasks WHERE kind='boost'",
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

    # ---------- общие помощники (только параметризованный SQL) ----------

    async def fetch_all(self, sql: str, params: Sequence[Any] = ()) -> list[aiosqlite.Row]:
        db = await self._connect()
        try:
            cur = await db.execute(sql, tuple(params))
            return list(await cur.fetchall())
        finally:
            await db.close()

    async def fetch_one(self, sql: str, params: Sequence[Any] = ()) -> aiosqlite.Row | None:
        db = await self._connect()
        try:
            cur = await db.execute(sql, tuple(params))
            return await cur.fetchone()
        finally:
            await db.close()

    async def execute(self, sql: str, params: Sequence[Any] = ()) -> int:
        db = await self._connect()
        try:
            cur = await db.execute(sql, tuple(params))
            await db.commit()
            return cur.rowcount
        finally:
            await db.close()

    # ---------- веб-админка: коды входа и сессии ----------

    async def create_login_code(
        self, code_hash: str, ip: str, ua: str, ttl: int = 180
    ) -> None:
        db = await self._connect()
        try:
            ts = now()
            await db.execute(
                "INSERT INTO web_login_codes(code_hash, ip, ua, created_at, expires_at)"
                " VALUES(?,?,?,?,?)",
                (code_hash, ip, ua, ts, ts + ttl),
            )
            await db.execute("DELETE FROM web_login_codes WHERE expires_at < ?", (ts - 3600,))
            await db.commit()
        finally:
            await db.close()

    async def approve_login_code(self, code_hash: str, user_id: int) -> bool:
        """Отметить код подтверждённым. True — если код существовал и не истёк."""
        db = await self._connect()
        try:
            cur = await db.execute(
                "UPDATE web_login_codes SET user_id=?, approved_at=?"
                " WHERE code_hash=? AND expires_at>=? AND approved_at IS NULL",
                (user_id, now(), code_hash, now()),
            )
            await db.commit()
            return cur.rowcount > 0
        finally:
            await db.close()

    async def approve_login_code_by_prefix(self, prefix: str, user_id: int) -> bool:
        """Подтвердить код по префиксу хеша (кнопка в боте, callback_data ≤ 64 байт)."""
        db = await self._connect()
        try:
            ts = now()
            cur = await db.execute(
                "UPDATE web_login_codes SET user_id=?, approved_at=?"
                " WHERE code_hash LIKE ? AND expires_at>=? AND approved_at IS NULL",
                (user_id, ts, prefix.replace("%", "") + "%", ts),
            )
            await db.commit()
            return cur.rowcount > 0
        finally:
            await db.close()

    async def take_login_code(self, code_hash: str) -> aiosqlite.Row | None:
        """Забрать подтверждённый код (одноразово)."""
        db = await self._connect()
        try:
            cur = await db.execute(
                "SELECT * FROM web_login_codes WHERE code_hash=? AND approved_at IS NOT NULL"
                " AND expires_at>=?",
                (code_hash, now()),
            )
            row = await cur.fetchone()
            if row is None:
                return None
            await db.execute("DELETE FROM web_login_codes WHERE code_hash=?", (code_hash,))
            await db.commit()
            return row
        finally:
            await db.close()

    async def create_web_session(
        self, token_hash: str, user_id: int, csrf: str, ip: str, ua: str, ttl: int = 12 * 3600
    ) -> None:
        db = await self._connect()
        try:
            ts = now()
            await db.execute(
                "INSERT INTO web_sessions(token_hash, user_id, csrf, ip, ua, created_at, last_seen, expires_at)"
                " VALUES(?,?,?,?,?,?,?,?)",
                (token_hash, user_id, csrf, ip, ua, ts, ts, ts + ttl),
            )
            await db.execute("DELETE FROM web_sessions WHERE expires_at < ?", (ts,))
            await db.commit()
        finally:
            await db.close()

    async def get_web_session(self, token_hash: str, idle_timeout: int = 30 * 60) -> aiosqlite.Row | None:
        db = await self._connect()
        try:
            cur = await db.execute(
                "SELECT * FROM web_sessions WHERE token_hash=? AND expires_at>=?",
                (token_hash, now()),
            )
            row = await cur.fetchone()
            if row is None:
                return None
            if int(row["last_seen"]) + idle_timeout < now():
                await db.execute("DELETE FROM web_sessions WHERE token_hash=?", (token_hash,))
                await db.commit()
                return None
            await db.execute(
                "UPDATE web_sessions SET last_seen=? WHERE token_hash=?", (now(), token_hash)
            )
            await db.commit()
            return row
        finally:
            await db.close()

    async def delete_web_session(self, token_hash: str) -> None:
        await self.execute("DELETE FROM web_sessions WHERE token_hash=?", (token_hash,))

    async def delete_user_sessions(self, user_id: int) -> None:
        await self.execute("DELETE FROM web_sessions WHERE user_id=?", (user_id,))

    # ---------- веб-админка: аудит и поддержка ----------

    async def audit(
        self,
        actor_id: int | None,
        action: str,
        target: str | None = None,
        detail: str | None = None,
        ip: str | None = None,
        ua: str | None = None,
    ) -> None:
        await self.execute(
            "INSERT INTO web_audit(actor_id, action, target, detail, ip, ua, created_at)"
            " VALUES(?,?,?,?,?,?,?)",
            (actor_id, action[:64], (target or "")[:128], (detail or "")[:500], ip, (ua or "")[:300], now()),
        )

    async def audit_tail(self, limit: int = 100) -> list[aiosqlite.Row]:
        return await self.fetch_all(
            "SELECT * FROM web_audit ORDER BY id DESC LIMIT ?", (limit,)
        )

    async def support_log_add(
        self, user_id: int, direction: str, text: str, admin_id: int | None = None
    ) -> None:
        await self.execute(
            "INSERT INTO support_log(user_id, direction, admin_id, text, created_at)"
            " VALUES(?,?,?,?,?)",
            (user_id, direction, admin_id, text[:4000], now()),
        )

    async def support_log_user(self, user_id: int, limit: int = 50) -> list[aiosqlite.Row]:
        return await self.fetch_all(
            "SELECT * FROM support_log WHERE user_id=? ORDER BY id DESC LIMIT ?",
            (user_id, limit),
        )

    async def support_threads(self, limit: int = 50) -> list[aiosqlite.Row]:
        return await self.fetch_all(
            """
            SELECT l.user_id, MAX(l.id) AS last_id, MAX(l.created_at) AS last_at,
                   u.username, u.first_name
            FROM support_log l LEFT JOIN users u ON u.id = l.user_id
            GROUP BY l.user_id ORDER BY last_id DESC LIMIT ?
            """,
            (limit,),
        )

    # ---------- веб-админка: выборки для экранов ----------

    async def admin_overview(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for key, sql in {
            "users": "SELECT COUNT(*) c FROM users",
            "banned": "SELECT COUNT(*) c FROM users WHERE banned=1",
            "tasks_active": "SELECT COUNT(*) c FROM tasks WHERE status='active'",
            "tasks_all": "SELECT COUNT(*) c FROM tasks",
            "pending": "SELECT COUNT(*) c FROM submissions WHERE status='pending'",
            "checks": "SELECT COUNT(*) c FROM checks",
            "support": "SELECT COUNT(DISTINCT user_id) c FROM support_log",
            "balance": "SELECT COALESCE(SUM(balance),0) c FROM users",
        }.items():
            row = await self.fetch_one(sql)
            out[key] = int(row["c"] if row else 0)
        return out

    async def admin_users(self, query: str = "", limit: int = 50, offset: int = 0) -> list[aiosqlite.Row]:
        q = query.strip()
        if q:
            like = f"%{q.lstrip('@')}%"
            return await self.fetch_all(
                "SELECT * FROM users WHERE username LIKE ? OR first_name LIKE ? OR CAST(id AS TEXT) LIKE ?"
                " ORDER BY created_at DESC LIMIT ? OFFSET ?",
                (like, like, like, limit, offset),
            )
        return await self.fetch_all(
            "SELECT * FROM users ORDER BY created_at DESC LIMIT ? OFFSET ?", (limit, offset)
        )

    async def admin_tasks(
        self, status: str | None = None, kind: str | None = None, limit: int = 50, offset: int = 0
    ) -> list[aiosqlite.Row]:
        sql = "SELECT t.*, u.username AS owner_username FROM tasks t LEFT JOIN users u ON u.id=t.owner_id WHERE 1=1"
        params: list[Any] = []
        if status:
            sql += " AND t.status=?"
            params.append(status)
        if kind:
            sql += " AND t.kind=?"
            params.append(kind)
        sql += " ORDER BY t.id DESC LIMIT ? OFFSET ?"
        params += [limit, offset]
        return await self.fetch_all(sql, params)

    async def admin_pending_submissions(self, limit: int = 100) -> list[aiosqlite.Row]:
        return await self.fetch_all(
            """
            SELECT s.*, t.title, t.kind, t.price, t.link, u.username, u.first_name, u.balance
            FROM submissions s
            JOIN tasks t ON t.id = s.task_id
            LEFT JOIN users u ON u.id = s.user_id
            WHERE s.status='pending' ORDER BY s.id DESC LIMIT ?
            """,
            (limit,),
        )

    async def admin_checks(self, limit: int = 100) -> list[aiosqlite.Row]:
        return await self.fetch_all(
            """
            SELECT c.*, u.username FROM checks c LEFT JOIN users u ON u.id=c.owner_id
            ORDER BY c.id DESC LIMIT ?
            """,
            (limit,),
        )

    async def admin_topups(self, limit: int = 100) -> list[aiosqlite.Row]:
        return await self.fetch_all(
            "SELECT tp.*, u.username FROM topups tp LEFT JOIN users u ON u.id=tp.user_id"
            " ORDER BY tp.id DESC LIMIT ?",
            (limit,),
        )


DB = Database(str(CONFIG.db_path))
