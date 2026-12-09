"""Базовые тесты без сети: уровни, экономика, чеки, дедупликация выполнений."""
from __future__ import annotations

import asyncio
import os
import tempfile

os.environ.setdefault("BOT_TOKEN", "0:test")

from app.config import CONFIG, BRAND  # noqa: E402
from app.db import Database  # noqa: E402
from app.services import levels  # noqa: E402


def test_levels_progression():
    assert levels.current_level(0).title == "Старт"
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
