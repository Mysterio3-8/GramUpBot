from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import AsyncMock, patch

from app.db import Database
from app.handlers import earn
from app.services import subscription_retention as retention


class SubscriptionRetentionTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.db = Database(str(Path(self.folder.name) / "app.sqlite3"))
        await self.db.init()
        await self.db.ensure_user(1, None, "Owner")
        await self.db.ensure_user(2, None, "Referrer")
        await self.db.ensure_user(3, None, "Performer", 2)
        conn = await self.db._connect()
        try:
            # Executed by the production promo-balance migration. Keep the
            # test usable independently of the companion checkout.
            columns = list(await (await conn.execute("PRAGMA table_info(users)")).fetchall())
            if not any(row["name"] == "bonus_balance" for row in columns):
                await conn.execute("ALTER TABLE users ADD COLUMN bonus_balance INTEGER NOT NULL DEFAULT 0")
            await conn.execute("UPDATE users SET bonus_balance=balance")
            await conn.commit()
        finally:
            await conn.close()
        self.chat = -10012345
        self.task = await self.db.create_task(1, "channel", "Subscription", "https://t.me/fixture", self.chat, 1200, 3)
        self.base = dict(await self.db.get_user(3))
        self.base_ref = dict(await self.db.get_user(2))
        self.clock = 1_800_000_000
        for target in ("app.db.now", "app.services.subscription_retention.now"):
            patcher = patch(target, side_effect=lambda: self.clock)
            patcher.start()
            self.addCleanup(patcher.stop)

    async def test_award_revoke_and_block_only_target(self) -> None:
        awards = await asyncio.gather(*[
            retention.award_subscription(self.task, 3, self.chat, db=self.db)
            for _ in range(8)
        ])
        self.assertEqual(sum(a.status == "awarded" for a in awards), 1)
        self.assertEqual((await self.db.get_user(3))["balance"], self.base["balance"] + 1200)
        self.assertEqual((await self.db.get_user(2))["balance"], self.base_ref["balance"] + 36)
        self.assertEqual((await self.db.get_task(self.task))["done"], 1)
        self.clock += retention.DAY
        revoked = await asyncio.gather(*[
            retention.revoke_for_observed_leave(3, self.chat, self.clock, db=self.db)
            for _ in range(6)
        ])
        self.assertEqual(sum(revoked), 1)
        self.assertEqual((await self.db.get_user(3))["balance"], self.base["balance"])
        self.assertEqual((await self.db.get_user(2))["balance"], self.base_ref["balance"])
        self.assertEqual((await self.db.get_user(3))["xp"], self.base["xp"])
        self.assertEqual((await self.db.get_task(self.task))["done"], 0)
        self.assertEqual((await self.db.get_submission(self.task, 3))["status"], "revoked")

        same = await self.db.create_task(1, "group", "Same", "https://t.me/same", self.chat, 1200, 3)
        other = await self.db.create_task(1, "group", "Other", "https://t.me/other", self.chat - 1, 1200, 3)
        self.assertEqual(await self.db.tasks_count("group", 3), 1)
        self.assertEqual([row["id"] for row in await self.db.available_tasks("group", 3, 0, 10)], [other])
        blocked = await retention.award_subscription(same, 3, self.chat, db=self.db)
        self.assertEqual(blocked.status, "blocked")
        self.clock += retention.DAY * retention.CONFIG.subscribe_hold_days
        self.assertEqual(await self.db.tasks_count("group", 3), 2)
        self.assertEqual((await retention.award_subscription(same, 3, self.chat, db=self.db)).status, "awarded")

    async def test_reversal_does_not_spend_promo_or_make_debt(self) -> None:
        await retention.award_subscription(self.task, 3, self.chat, db=self.db)
        await self.db.add_balance(3, -1100)
        await self.db.add_balance(2, -36)
        self.clock += retention.DAY
        self.assertEqual(await retention.revoke_for_observed_leave(3, self.chat, self.clock, db=self.db), 1)
        self.assertEqual((await self.db.get_user(3))["balance"], self.base["balance"])
        self.assertEqual((await self.db.get_user(2))["balance"], self.base_ref["balance"])
        conn = await self.db._connect()
        try:
            row = await (await conn.execute("SELECT recovered,ref_recovered FROM subscription_retention")).fetchone()
            self.assertEqual(tuple(row), (100, 0))
        finally:
            await conn.close()

    async def test_left_after_deadline_does_not_remove_reward(self) -> None:
        await retention.award_subscription(self.task, 3, self.chat, db=self.db)
        self.clock += retention.DAY * retention.CONFIG.subscribe_hold_days
        self.assertEqual(await retention.revoke_for_observed_leave(3, self.chat, self.clock, db=self.db), 0)
        self.assertEqual((await self.db.get_user(3))["balance"], self.base["balance"] + 1200)

    async def test_worker_checks_member_only_if_bot_can_verify(self) -> None:
        await retention.award_subscription(self.task, 3, self.chat, db=self.db)
        self.clock += retention.RETRY
        membership = []

        class FakeBot:
            id = 100
            admin = False

            async def get_chat_member(self, chat_id, user_id):
                membership.append((chat_id, user_id))
                if user_id == self.id:
                    return SimpleNamespace(status="administrator" if self.admin else "member")
                return SimpleNamespace(status="left")

            async def send_message(self, user_id, message):
                pass

        bot = FakeBot()
        await retention.check_subscriptions(bot, db=self.db)
        self.assertEqual(membership, [(self.chat, bot.id)])
        self.assertEqual((await self.db.get_submission(self.task, 3))["status"], "confirmed")
        self.clock += retention.RETRY
        bot.admin = True
        await retention.check_subscriptions(bot, db=self.db)
        self.assertEqual((await self.db.get_submission(self.task, 3))["status"], "revoked")

    async def test_check_callback_and_leave_event(self) -> None:
        call = SimpleNamespace(
            data=f"earn:check:{self.task}:channel:0",
            from_user=SimpleNamespace(id=3),
            answer=AsyncMock(),
            message=None,
        )
        bot = SimpleNamespace(send_message=AsyncMock())
        award = retention.award_subscription
        revoke = retention.revoke_for_observed_leave

        async def award_fixture(*args, **kwargs):
            return await award(*args, db=self.db, **kwargs)

        async def revoke_fixture(*args, **kwargs):
            return await revoke(*args, db=self.db, **kwargs)

        with patch.object(earn, "DB", self.db), patch.object(
            earn.task_service, "is_subscribed", AsyncMock(return_value=True)
        ), patch.object(earn, "_refresh", AsyncMock()), patch.object(
            retention, "award_subscription", award_fixture
        ), patch.object(retention, "revoke_for_observed_leave", revoke_fixture):
            await earn.cb_check(call, bot)
            self.assertIn("Не отписывайтесь", call.answer.call_args.args[0])
            self.clock += retention.DAY
            user = SimpleNamespace(id=3)
            leave = SimpleNamespace(
                chat=SimpleNamespace(id=self.chat),
                from_user=user,
                date=datetime.fromtimestamp(self.clock, tz=timezone.utc),
                old_chat_member=SimpleNamespace(user=user, status="member"),
                new_chat_member=SimpleNamespace(user=user, status="left"),
            )
            await retention.track_member_leave(leave, bot)
            bot.send_message.assert_awaited_once()
        self.assertEqual((await self.db.get_submission(self.task, 3))["status"], "revoked")

    async def test_not_own_campaign_or_wrong_chat(self) -> None:
        self.assertEqual((await retention.award_subscription(self.task, 1, self.chat, db=self.db)).status, "unavailable")
        self.assertEqual((await retention.award_subscription(self.task, 3, self.chat - 1, db=self.db)).status, "unavailable")

    async def test_recent_leave_is_honored_if_update_arrives_late(self) -> None:
        await retention.award_subscription(self.task, 3, self.chat, db=self.db)
        at = self.clock + retention.DAY
        self.clock += retention.DAY * retention.CONFIG.subscribe_hold_days
        self.assertEqual(await retention.revoke_for_observed_leave(3, self.chat, at, db=self.db), 1)


if __name__ == "__main__":
    unittest.main()
