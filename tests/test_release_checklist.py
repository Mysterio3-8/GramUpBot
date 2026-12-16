import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

from app.config import CONFIG
from app.db import Database
from app.handlers import advertise, forced_sub, start
from app.main import publish_commands


def test_wallet_funds_are_separated_and_writes_are_atomic(tmp_path):
    async def scenario():
        db = Database(str(tmp_path / "wallet.db"))
        await db.init()
        await db.ensure_user(1, "demo", "Demo")
        assert await db.create_funded_check(1, 1000, 1, 1000, "unverified") is None
        await db.set_field(1, "verified", 1)
        assert await db.create_funded_check(1, 1000, 1, 1000, "bonus_locked") is None
        await db.add_balance(1, 2000)
        task = await db.create_funded_task(1, "post", "Post", "https://t.me/demo/1", -1, 300, 10, 3600, auto=1)
        assert task is not None
        assert await db.create_funded_task(1, "post", "Post", "https://t.me/demo/1", -1, 300, 10, 3600, auto=1) == task
        user = await db.get_user(1)
        assert user["balance"] == CONFIG.start_bonus - 1600
        assert user["bonus_balance"] == CONFIG.start_bonus - 3600
        codes = ("one", "two", "three")
        results = await asyncio.gather(*(db.create_funded_check(1, 1000, 1, 1000, code, limit=2000) for code in codes))
        assert sum(res is not None for res in results) == 2
        user = await db.get_user(1)
        assert user["balance"] == user["bonus_balance"]
    asyncio.run(scenario())


def test_first_referral_bonus_and_topup_are_idempotent(tmp_path):
    async def scenario():
        db = Database(str(tmp_path / "topups.db"))
        await db.init()
        await db.ensure_user(1, "inviter", "Inviter")
        await db.ensure_user(2, "friend", "Friend", ref_id=1)
        await db.create_topup(2, 50, 90000, "first")
        assert await db.complete_topup("first", user_id=1, stars=50) is None
        assert await db.complete_topup("first", user_id=2, stars=49) is None
        first = await asyncio.gather(*(db.complete_topup("first", user_id=2, stars=50) for _ in range(2)))
        assert [x["credited_ref"] for x in first if x] == [1]
        await db.create_topup(2, 50, 90000, "second")
        assert (await db.complete_topup("second", user_id=2, stars=50))["credited_ref"] is None
        inviter, friend = await db.get_user(1), await db.get_user(2)
        assert inviter["balance"] == CONFIG.start_bonus + CONFIG.referral_bonus
        assert await db.refs_total_earned(1) == CONFIG.referral_bonus == 35000
        assert friend["balance"] == CONFIG.start_bonus + 180000
    asyncio.run(scenario())


def test_single_welcome_message_contains_start_keyboard():
    async def scenario():
        msg = SimpleNamespace(
            from_user=SimpleNamespace(first_name="<Илья>"),
            answer_animation=AsyncMock(),
            answer=AsyncMock(),
        )
        await start.send_welcome(msg)
        msg.answer_animation.assert_awaited_once()
        msg.answer.assert_not_awaited()
        args = msg.answer_animation.await_args.kwargs
        assert "&lt;Илья&gt;" in args["caption"]
        assert args["reply_markup"].keyboard
        msg.answer_animation.side_effect = RuntimeError("fixture asset error")
        await start.send_welcome(msg)
        msg.answer.assert_awaited_once()
        assert msg.answer.await_args.kwargs["reply_markup"].keyboard
    asyncio.run(scenario())


def test_pricing_and_single_listed_command():
    async def scenario():
        assert [advertise.KIND_MIN_PRICE[k] for k in ("bot", "channel", "group", "post")] == [10000, 1200, 1200, 300]
        bot = SimpleNamespace(set_my_commands=AsyncMock())
        await publish_commands(bot)
        assert bot.set_my_commands.await_count >= 2
        for call in bot.set_my_commands.await_args_list:
            assert [command.command for command in call.args[0]] == ["start"]
    asyncio.run(scenario())


def test_warning_is_deleted_after_configured_default(monkeypatch):
    async def scenario():
        sleep, delete = AsyncMock(), AsyncMock()
        monkeypatch.setattr(forced_sub.asyncio, "sleep", sleep)
        await forced_sub._delete_later(SimpleNamespace(delete=delete))
        sleep.assert_awaited_once_with(15)
        delete.assert_awaited_once()
    asyncio.run(scenario())


def test_force_sub_settings_default_off_and_persist(tmp_path):
    async def scenario():
        db = Database(str(tmp_path / "groups.db"))
        await db.init()
        await db.ensure_user(1, "owner", "Owner")
        await db.upsert_force_sub(1, -100500, "Group")
        row = await db.get_force_sub_by_chat(-100500)
        assert row["autodelete_sec"] == 0
        assert row["hide_links"] == 0
        assert row["ephemeral"] == 0
        await db.set_force_setting(-100500, "autodelete_sec", 45)
        await db.set_force_setting(-100500, "hide_links", 1)
        await db.set_force_setting(-100500, "ephemeral", 1)
        row = await db.get_force_sub_by_chat(-100500)
        assert row["autodelete_sec"] == 45
        assert row["hide_links"] == 1
        assert row["ephemeral"] == 1
        try:
            await db.set_force_setting(-100500, "channels", 1)
        except ValueError:
            pass
        else:
            raise AssertionError("unknown setting must be rejected")
    asyncio.run(scenario())


def test_enforce_subscription_ephemeral_hides_links_and_autodeletes(monkeypatch):
    async def scenario():
        forced_sub._warned.clear()
        row = {
            "channels": "@testchannel",
            "hide_links": 1,
            "ephemeral": 1,
            "autodelete_sec": 30,
        }
        message = SimpleNamespace(
            chat=SimpleNamespace(id=-100777),
            from_user=SimpleNamespace(id=777, is_bot=False),
            sender_chat=None,
            text="привет",
            delete=AsyncMock(),
            answer=AsyncMock(),
        )
        bot = SimpleNamespace(send_message=AsyncMock(return_value=SimpleNamespace(delete=AsyncMock())))
        monkeypatch.setattr(forced_sub.DB, "get_force_sub_by_chat", AsyncMock(return_value=row))
        monkeypatch.setattr(forced_sub, "_is_admin", AsyncMock(return_value=False))
        monkeypatch.setattr(forced_sub, "_check_user", AsyncMock(return_value=False))
        scheduled: list[int] = []
        monkeypatch.setattr(
            forced_sub, "_schedule_warning_removal", lambda _msg, delay: scheduled.append(delay)
        )
        await forced_sub.enforce_subscription(message, bot)
        message.delete.assert_awaited_once()
        kwargs = bot.send_message.await_args.kwargs
        sent_text = bot.send_message.await_args.args[1]
        assert kwargs["receiver_user_id"] == 777
        assert "@testchannel" not in sent_text
        assert scheduled == [30]
    asyncio.run(scenario())


def test_main_and_help_link_visibility(monkeypatch):
    from types import SimpleNamespace
    from app import config, help_bot, keyboards

    def links(menu):
        return [b.url for row in menu.inline_keyboard for b in row if b.url]

    # Simulate a leftover brand attribute as well as an old deployment variable.
    old_url = "https://vk.ru/old-pr-tron"
    monkeypatch.setenv("BRAND_VK_LINK", old_url)
    old_brand = SimpleNamespace(**vars(help_bot.BRAND), vk_link=old_url)
    monkeypatch.setattr(help_bot, "BRAND", old_brand)
    monkeypatch.setattr(config, "BRAND", old_brand)
    for menu in (help_bot.menu(), keyboards.links_menu()):
        assert old_url not in links(menu)
        assert old_brand.news_link in links(menu)



def test_help_start_returns_main_and_news_buttons():
    from app import help_bot
    async def scenario():
        msg = SimpleNamespace(from_user=SimpleNamespace(id=40, first_name="Тест"), answer=AsyncMock(), answer_photo=AsyncMock())
        state = SimpleNamespace(clear=AsyncMock())
        await help_bot.cmd_start(msg, state)
        state.clear.assert_awaited_once()
        keyboard = msg.answer.await_args.kwargs["reply_markup"]
        urls = [b.url for row in keyboard.inline_keyboard for b in row if b.url]
        assert f"https://t.me/{CONFIG.username}" in urls
    asyncio.run(scenario())


def test_web_admin_login_navigation_and_health(tmp_path, monkeypatch):
    from aiohttp import CookieJar
    from aiohttp.test_utils import TestClient, TestServer
    from app.web import security, server
    async def scenario():
        db = Database(str(tmp_path / "web-admin.db"))
        setattr_config = SimpleNamespace(token="123456:fixture", help_token="", admin_ids=(42,), username="PRTronBot")
        monkeypatch.setattr(server, "CONFIG", setattr_config)
        monkeypatch.setattr(security, "CONFIG", setattr_config)
        monkeypatch.setattr(security, "SECURE_COOKIE", False)
        monkeypatch.setattr(security, "LIMITER", security.RateLimiter())
        monkeypatch.setattr(server, "DB", db)
        monkeypatch.setattr(security, "DB", db)
        async with TestClient(TestServer(server.create_app()), cookie_jar=CookieJar(unsafe=True)) as c:
            assert (await c.get("/healthz")).status == 200
            assert (await c.get("/users", allow_redirects=False)).headers["Location"] == "/login"
            login = await c.post("/login/start")
            assert login.status == 200
            code = (await login.json())["code"]
            digest = security.token_hash(code)
            assert await db.approve_login_code_by_prefix(digest[:40], 42)
            auth = await c.get("/login/poll", params={"code":code})
            assert (await auth.json())["status"] == "ok"
            for path in ("/", "/users", "/tasks", "/submissions", "/checks", "/support", "/broadcast", "/audit"):
                response = await c.get(path, allow_redirects=False)
                assert response.status == 200, (path, await response.text())
    asyncio.run(scenario())
