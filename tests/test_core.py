"""Базовые тесты без сети: уровни, экономика, чеки, дедупликация выполнений."""
from __future__ import annotations

import asyncio
import os
import tempfile

os.environ.setdefault("BOT_TOKEN", "0:test")

from app.config import CONFIG, BRAND  # noqa: E402
from app.db import Database  # noqa: E402
from app.services import levels, wallet  # noqa: E402


def test_levels_progression():
    assert levels.current_level(0).title == "Новичок"
    assert levels.current_level(499).number == 1
    assert levels.current_level(500).number == 2
    assert levels.current_level(1500).number == 3
    assert levels.current_level(5000).number == 4
    assert levels.current_level(10_000).number == 5
    assert levels.current_level(10_000, refs=100).number == 6
    assert levels.current_level(10_000, refs=500).number == 7


def test_progress_labels():
    lvl, cur, target, label = levels.progress(20)
    assert lvl.number == 1 and cur == 20 and target == 500
    assert label == "20/500 XP"

    lvl, cur, target, label = levels.progress(10_000, refs=0)
    assert lvl.number == 5 and label == "максимум"

    lvl, cur, target, label = levels.progress(10_000, refs=120)
    assert lvl.number == 6 and "120/500" in label


def test_check_limits():
    assert levels.check_limit(levels.LEVELS[0]) == "недоступно"
    assert "200 000" in levels.check_limit(levels.LEVELS[1])
    assert levels.check_limit(levels.LEVELS[4]) == "∞"


def test_topup_rate():
    # 1 звезда = 1 800 TRON, пакет 50⭐ = 90 000 TRON
    assert CONFIG.to_rate(50) == 90_000
    assert CONFIG.to_rate(1) == 1_800
    assert BRAND.currency == "TRON"
    # обратный курс с округлением вверх и минимумом в 50 ⭐
    assert CONFIG.to_stars(90_000) == 50
    assert CONFIG.to_stars(1_801) == 50
    assert CONFIG.to_stars(180_000) == 100


def test_checks_flow():
    async def scenario():
        tmp = tempfile.mkdtemp(prefix="PRTron_test_")
        db = Database(os.path.join(tmp, "test.db"))
        await db.init()
        await db.ensure_user(1, "owner", "Owner")
        await db.ensure_user(2, "claimer", "Claimer")
        await db.add_balance(1, 100_000)

        check_id = await db.create_check(1, 10_000, 2, 5_000, "abc123")
        assert check_id > 0
        assert await db.checks_sum_today(1) == 10_000

        status, amount = await db.claim_check("abc123", 2)
        assert (status, amount) == ("ok", 5_000)
        assert (await db.get_user(2))["balance"] == CONFIG.start_bonus + 5_000

        status, _ = await db.claim_check("abc123", 2)
        assert status == "already"

        status, _ = await db.claim_check("missing", 2)
        assert status == "missing"

    asyncio.run(scenario())


def test_admin_has_infinite_balance(monkeypatch=None):
    """Админ не ограничен балансом, обычный пользователь — ограничен."""
    original = CONFIG.admin_ids
    object.__setattr__(CONFIG, "admin_ids", (777,))
    try:
        assert wallet.unlimited(777) is True
        assert wallet.unlimited(778) is False
        assert wallet.fmt_balance(777, 0) == "∞"
        assert wallet.fmt_balance(778, 1234) == "1 234"
        assert wallet.can_afford(777, 0, 10_000_000) is True
        assert wallet.can_afford(778, 100, 200) is False
        assert wallet.can_afford(778, 200, 200) is True
    finally:
        object.__setattr__(CONFIG, "admin_ids", original)


def test_web_login_code_prefix_approval():
    async def scenario():
        tmp = tempfile.mkdtemp(prefix="PRTron_test_")
        db = Database(os.path.join(tmp, "test.db"))
        await db.init()
        digest = "a" * 64
        await db.create_login_code(digest, "127.0.0.1", "pytest", ttl=180)

        # код ещё не подтверждён
        row = await db.fetch_one("SELECT * FROM web_login_codes WHERE code_hash=?", (digest,))
        assert row["approved_at"] is None

        assert await db.approve_login_code_by_prefix(digest[:40], 555) is True
        row = await db.fetch_one("SELECT * FROM web_login_codes WHERE code_hash=?", (digest,))
        assert int(row["user_id"]) == 555

        # повторное подтверждение невозможно
        assert await db.approve_login_code_by_prefix(digest[:40], 555) is False

        # подделанный префикс не проходит
        await db.create_login_code("b" * 64, "127.0.0.1", "pytest", ttl=180)
        assert await db.approve_login_code_by_prefix("c" * 40, 555) is False

        taken = await db.take_login_code(digest)
        assert taken is not None and int(taken["user_id"]) == 555
        # код одноразовый
        assert await db.take_login_code(digest) is None

    asyncio.run(scenario())


def test_submission_dedup_and_reward():
    async def scenario():
        tmp = tempfile.mkdtemp(prefix="PRTron_test_")
        db = Database(os.path.join(tmp, "test.db"))
        await db.init()
        await db.ensure_user(10, "advertiser", "Adv")
        await db.ensure_user(11, "worker", "Worker")
        task_id = await db.create_task(10, "post", "Test", "https://t.me/x/1", None, 1_000, 5)

        assert await db.add_submission(task_id, 11, 1_000, "pending") is True
        assert await db.add_submission(task_id, 11, 1_000, "pending") is False

        row = await db.confirm_submission(task_id, 11)
        assert row is not None
        task = await db.get_task(task_id)
        assert task["done"] == 1

        # повторное подтверждение уже невозможно
        assert await db.confirm_submission(task_id, 11) is None

    asyncio.run(scenario())


def test_refs_total_earned_sums_settings():
    """Реферальный доход лежит в settings как отдельные ключи ref_total:<id>:*."""
    async def scenario():
        tmp = tempfile.mkdtemp(prefix="PRTron_test_")
        db = Database(os.path.join(tmp, "test.db"))
        await db.init()
        await db.bump_setting_int("ref_total:55:task", 700)
        await db.bump_setting_int("ref_total:55:topup", 300)
        await db.bump_setting_int("ref_total:99:task", 5_000)
        assert await db.refs_total_earned(55) == 1_000
        assert await db.refs_total_earned(99) == 5_000
        assert await db.refs_total_earned(1) == 0

    asyncio.run(scenario())


def test_same_origin_handles_null_origin():
    """Referrer-Policy: no-referrer даёт Origin: null — CSRF-токен всё равно проверяется."""
    from app.web import security as S

    class Req:
        def __init__(self, headers):
            self.headers = headers

    assert S.same_origin(Req({"Origin": "null", "Sec-Fetch-Site": "same-origin"})) is True
    assert S.same_origin(Req({"Origin": "https://admin.example", "Host": "admin.example"})) is True
    assert S.same_origin(Req({"Origin": "https://evil.example", "Host": "admin.example"})) is False
    assert S.same_origin(Req({"Sec-Fetch-Site": "cross-site"})) is False


def test_start_bonus_cannot_be_sent_by_check():
    """Стартовый бонус тратится на рекламу, но чеком не переводится."""

    async def scenario():
        tmp = tempfile.mkdtemp(prefix="PRTron_test_")
        db = Database(os.path.join(tmp, "test.db"))
        await db.init()
        user = await db.ensure_user(20, "new", "New")
        start = CONFIG.start_bonus
        assert int(user["balance"]) == start
        assert int(user["bonus_balance"]) == start

        # чек из чистого бонуса создать нельзя
        assert await db.spend(20, 1_000, real_only=True) is False
        # а на рекламу бонус тратится первым
        assert await db.spend(20, 1_000) is True
        user = await db.get_user(20)
        assert int(user["balance"]) == start - 1_000
        assert int(user["bonus_balance"]) == start - 1_000

        # заработал 3 000 — только эта часть доступна чекам
        await db.add_balance(20, 3_000)
        user = await db.get_user(20)
        assert int(user["balance"]) - int(user["bonus_balance"]) == 3_000
        assert await db.spend(20, 3_000, real_only=True) is True
        user = await db.get_user(20)
        assert int(user["balance"]) == start - 1_000
        assert int(user["bonus_balance"]) == start - 1_000

    asyncio.run(scenario())


def test_bonus_migration_for_old_database():
    """База без колонки bonus_balance получает её и помечает стартовый бонус."""

    async def scenario():
        import sqlite3

        tmp = tempfile.mkdtemp(prefix="PRTron_test_")
        path = os.path.join(tmp, "old.db")
        db = Database(path)
        await db.init()
        con = sqlite3.connect(path)
        con.execute("ALTER TABLE users DROP COLUMN bonus_balance")
        con.execute("INSERT INTO users(id, balance, created_at) VALUES(21, 7000, 0)")
        con.execute(
            "INSERT INTO grants(user_id, kind, amount, created_at) VALUES(21, 'start', 5000, 0)"
        )
        con.commit()
        con.close()

        await db.init()
        row = await db.get_user(21)
        assert int(row["bonus_balance"]) == 5_000
        # остаток сверх бонуса — реальные TRON
        assert int(row["balance"]) - int(row["bonus_balance"]) == 2_000

    asyncio.run(scenario())


def test_bonus_migration_does_not_relabel_earned_money_on_restart():
    """Повторный init() не должен превращать заработанные TRON в стартовый бонус."""

    async def scenario():
        tmp = tempfile.mkdtemp(prefix="PRTron_test_")
        db = Database(os.path.join(tmp, "restart.db"))
        await db.init()
        await db.ensure_user(22, "worker", "Worker")
        # потратил весь стартовый бонус на рекламу
        assert await db.spend(22, CONFIG.start_bonus) is True
        # заработал 3 000 на заданиях
        await db.add_balance(22, 3_000)

        # рестарт процесса — миграция не должна трогать bonus_balance
        await db.init()
        row = await db.get_user(22)
        assert int(row["bonus_balance"]) == 0
        assert int(row["balance"]) == 3_000
        # заработанное остаётся доступным для чеков
        assert await db.spend(22, 3_000, real_only=True) is True

    asyncio.run(scenario())
