from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import urlencode

from aiohttp.test_utils import TestClient, TestServer

from app.db import Database
from app.handlers import checks
from app.keyboards import verify_menu
from app.web import server, verify

TOKEN = "123456789:telegram-test-token-not-for-production"


def signed_init_data(user_id: int, auth_date: int, *, token: str = TOKEN) -> str:
    fields = {
        "auth_date": str(auth_date),
        "query_id": "test-query",
        "user": json.dumps({"id": user_id, "first_name": "Тест"}, ensure_ascii=False),
    }
    message = "\n".join(f"{key}={value}" for key, value in sorted(fields.items())).encode()
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    fields["hash"] = hmac.new(secret, message, hashlib.sha256).hexdigest()
    return urlencode(fields)


def test_verification_data_freshness_and_bot_identity():
    current = 1_700_000_000
    token = signed_init_data(101, current)
    assert verify.telegram_user_id(token, TOKEN, now=current) == 101
    assert verify.telegram_user_id(token, "999:another-test-bot", now=current) is None
    assert verify.telegram_user_id(token, TOKEN, now=current + verify.MAX_AGE + 1) is None
    assert verify.telegram_user_id(token, TOKEN, now=current - verify.FUTURE_SKEW - 1) is None
    assert verify.telegram_user_id(None, TOKEN, now=current) is None


def test_verify_page_confirms_existing_account_then_enables_check_form(tmp_path, monkeypatch):
    async def run():
        db = Database(str(tmp_path / "test.sqlite"))
        monkeypatch.setattr(server, "DB", db)
        monkeypatch.setattr(verify, "DB", db)
        monkeypatch.setattr(checks, "DB", db)
        monkeypatch.setattr(server, "CONFIG", SimpleNamespace(token=TOKEN, help_token="", admin_ids=()))
        monkeypatch.setattr(verify, "CONFIG", SimpleNamespace(token=TOKEN))
        async with TestClient(TestServer(server.create_app())) as client:
            await db.ensure_user(101, None, "Тест")
            await db.ensure_user(102, None, "Заблокирован")
            await db.set_field(102, "banned", 1)
            message = SimpleNamespace(chat=SimpleNamespace(type="private"), answer=AsyncMock())
            callback = SimpleNamespace(from_user=SimpleNamespace(id=101), message=message, answer=AsyncMock())
            state = SimpleNamespace(set_state=AsyncMock(), update_data=AsyncMock())
            await checks.cb_verify(callback)
            await checks.cb_create(callback, state)
            assert not (await db.get_user(101))["verified"]
            state.set_state.assert_not_awaited()
            button = message.answer.call_args.kwargs["reply_markup"].inline_keyboard[0][0]
            assert button.web_app.url.startswith("https://")
            assert button.web_app.url.endswith("/verify")
            assert verify_menu(private_chat=False).inline_keyboard[0][0].web_app is None

            page = await client.get("/verify")
            assert page.status == 200 and "/static/verify.js" in await page.text()
            assert "https://telegram.org/js/telegram-web-app.js" in page.headers["Content-Security-Policy"]
            assert page.headers["Cache-Control"] == "no-store"
            assert "telegram.org" not in (await client.get("/login")).headers["Content-Security-Policy"]
            script = await client.get("/static/verify.js")
            assert script.status == 200 and script.content_type == "application/javascript"

            current = int(time.time())
            denied = await client.post("/verify", json={"init_data": signed_init_data(101, current - 400)})
            assert denied.status == 401
            assert not (await db.get_user(101))["verified"]
            assert (await client.post("/verify", json={"init_data": signed_init_data(102, current)})).status == 403
            assert (await client.post("/verify", json={"init_data": signed_init_data(104, current)})).status == 403
            assert await db.get_user(104) is None

            confirmed = await client.post("/verify", json={"init_data": signed_init_data(101, current)})
            assert confirmed.status == 200 and (await confirmed.json()) == {"verified": True}
            assert server.S.SESSION_COOKIE not in confirmed.cookies
            assert (await db.get_user(101))["verified"] == 1
            assert not (await db.get_user(102))["verified"]
            await db.add_balance(101, 1000)
            await checks.cb_create(callback, state)
            state.set_state.assert_awaited_once_with(checks.CheckState.amount)

    asyncio.run(run())
