"""Подтверждение владения Telegram-аккаунтом для допуска к чекам."""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import time
from urllib.parse import parse_qsl

from aiohttp import web

from ..config import CONFIG
from ..db import DB
from .security import too_many

MAX_INIT_DATA = 8192
MAX_AGE = 300
FUTURE_SKEW = 30
_VALID_HASH = re.compile(r"[0-9a-f]{64}")
_VALID_DATE = re.compile(r"[0-9]{1,14}")


def telegram_user_id(init_data: object, token: str, *, now: int | None = None) -> int | None:
    """Возвращает только ID пользователя из свежего, подписанного Telegram initData."""
    if not token or not isinstance(init_data, str) or not (1 <= len(init_data) <= MAX_INIT_DATA):
        return None
    try:
        pairs = parse_qsl(init_data, keep_blank_values=True, strict_parsing=True, errors="strict", max_num_fields=32)
    except ValueError:
        return None
    fields = dict(pairs)
    if len(fields) != len(pairs) or any(
        not key or "=" in key or any(c in key or c in value for c in ("\r", "\n")) for key, value in pairs
    ):
        return None
    sent = fields.pop("hash", "")
    if _VALID_HASH.fullmatch(sent) is None:
        return None
    signed = "\n".join(f"{key}={value}" for key, value in sorted(fields.items()))
    key = hmac.digest(b"WebAppData", token.encode("utf-8"), hashlib.sha256)
    expected = hmac.new(key, signed.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sent, expected):
        return None
    date = fields.get("auth_date", "")
    if _VALID_DATE.fullmatch(date) is None:
        return None
    age = (int(time.time()) if now is None else now) - int(date)
    if age < -FUTURE_SKEW or age > MAX_AGE:
        return None
    try:
        user = json.loads(fields["user"])
    except (KeyError, ValueError, RecursionError):
        return None
    user_id = user.get("id") if isinstance(user, dict) else None
    return user_id if type(user_id) is int and 0 < user_id < 2**63 else None


VERIFY_HTML = """<!doctype html>
<html lang="ru"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>Подтверждение аккаунта · PR TRON</title>
<style>
*{box-sizing:border-box}
body{margin:0;padding:24px;padding-top:max(24px,env(safe-area-inset-top));
background:var(--tg-theme-bg-color,#10201b);color:var(--tg-theme-text-color,#fff);
font:16px/1.5 system-ui,sans-serif}
main{width:min(100%,420px);margin:38px auto}
h1{font-size:clamp(22px,6vw,32px);line-height:1.15}
button{border:none;border-radius:12px;width:100%;margin-top:12px;min-height:48px;
font:inherit;font-weight:650;cursor:pointer;background:var(--tg-theme-button-color,#10b981);
color:var(--tg-theme-button-text-color,#092117)}
button:disabled{opacity:.55;cursor:default}
</style>
<script defer src="https://telegram.org/js/telegram-web-app.js?65"></script>
<script defer src="/static/verify.js"></script>
</head><body><main>
<h1>Подтвердите аккаунт Telegram</h1>
<p>Чеки доступны после подтверждения. Номер телефона и пароль не нужны.</p>
<button type="button" id="verify" disabled>Подтвердить</button>
<p id="status" role="status" aria-live="polite"></p>
<noscript>Откройте «Чеки» в боте и нажмите «Пройти верификацию».</noscript>
</main></body></html>"""

VERIFY_JS = """(() => {
  const button = document.querySelector('#verify');
  const status = document.querySelector('#status');
  const app = window.Telegram?.WebApp;
  app?.ready?.();
  if (!app?.initData) {
    status.textContent = 'Откройте эту страницу из раздела «Чеки» в @PRTronBot.';
    return;
  }
  let verified = false;
  button.disabled = false;
  button.addEventListener('click', async () => {
    if (verified) { app.close(); return; }
    button.disabled = true;
    status.textContent = 'Подтверждаем аккаунт…';
    try {
      const response = await fetch('/verify', {
        method: 'POST', credentials: 'omit',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({init_data: app.initData}),
      });
      if (response.ok && (await response.json()).verified === true) {
        status.textContent = 'Аккаунт подтверждён. Теперь можно создать чек.';
        button.textContent = 'Вернуться в бот';
        button.disabled = false;
        verified = true;
        return;
      }
      status.textContent = response.status === 401
        ? 'Сессия истекла. Закройте страницу и снова откройте её из бота.'
        : response.status === 403
          ? 'Не удалось подтвердить аккаунт. Откройте бота и выполните /start.'
          : 'Не удалось подтвердить аккаунт. Попробуйте чуть позже.';
      button.disabled = response.status === 401 || response.status === 403;
    } catch {
      status.textContent = 'Нет связи с сервером. Попробуйте ещё раз.';
      button.disabled = false;
    }
  });
})();"""


async def verify_page(_: web.Request) -> web.Response:
    return web.Response(text=VERIFY_HTML, content_type="text/html")


async def verify_script(_: web.Request) -> web.Response:
    return web.Response(text=VERIFY_JS, content_type="application/javascript")


async def verify_submit(request: web.Request) -> web.Response:
    if too_many(request, "verify", 30, 60):
        return web.json_response({"verified": False}, status=429)
    if request.content_type != "application/json":
        return web.json_response({"verified": False}, status=415)
    try:
        payload = await request.json()
    except (ValueError, RecursionError):
        return web.json_response({"verified": False}, status=400)
    if not isinstance(payload, dict):
        return web.json_response({"verified": False}, status=400)
    user_id = telegram_user_id(payload.get("init_data"), CONFIG.token)
    if user_id is None:
        return web.json_response({"verified": False}, status=401)
    # Не создаём аккаунт, не начисляем бонус и не выдаём сессию веб-админки.
    changed = await DB.execute("UPDATE users SET verified=1 WHERE id=? AND banned=0", (user_id,))
    return web.json_response({"verified": bool(changed)}, status=200 if changed else 403)
