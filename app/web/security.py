"""Безопасность веб-админки: сессии, CSRF, rate limit, заголовки.

Принципы:
- в БД лежат только SHA-256 от токенов (утечка базы не даёт войти);
- cookie HttpOnly + Secure + SameSite=Lax, без Domain;
- одноразовые коды входа с TTL и привязкой к IP;
- CSRF-токен на сессию, проверка Origin/Sec-Fetch-Site;
- rate limit по IP на вход и на запросы.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import time
from collections import defaultdict, deque

from aiohttp import web

from ..config import CONFIG
from ..db import DB

SESSION_COOKIE = os.getenv("WEB_COOKIE_NAME", "prtron_sid")
CSRF_FIELD = "_csrf"
SESSION_TTL = int(os.getenv("WEB_SESSION_TTL", str(12 * 3600)))
IDLE_TTL = int(os.getenv("WEB_IDLE_TTL", str(30 * 60)))
SECURE_COOKIE = os.getenv("WEB_SECURE_COOKIE", "1") == "1"
LOGIN_CODE_TTL = int(os.getenv("WEB_LOGIN_TTL", "180"))


def new_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def client_ip(request: web.Request) -> str:
    """IP клиента. nginx передаёт X-Real-IP; доверяем только локальному прокси."""
    peer = request.remote or ""
    if peer in {"127.0.0.1", "::1"}:
        return request.headers.get("X-Real-IP") or request.headers.get("X-Forwarded-For", peer).split(",")[0].strip()
    return peer


def user_agent(request: web.Request) -> str:
    return (request.headers.get("User-Agent") or "")[:300]


class RateLimiter:
    """Скользящее окно: не больше N событий за window секунд на ключ."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str, limit: int, window: int) -> bool:
        ts = time.monotonic()
        q = self._hits[key]
        while q and q[0] < ts - window:
            q.popleft()
        if len(q) >= limit:
            return False
        q.append(ts)
        return True

    def reset(self, key: str) -> None:
        self._hits.pop(key, None)


LIMITER = RateLimiter()


def too_many(request: web.Request, key: str, limit: int, window: int) -> bool:
    return not LIMITER.allow(f"{key}:{client_ip(request)}", limit, window)


# ---------------- сессии ----------------

async def load_session(request: web.Request) -> dict | None:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    row = await DB.get_web_session(token_hash(token), IDLE_TTL)
    if row is None:
        return None
    request["session_token"] = token
    return dict(row)


def set_session_cookie(response: web.Response, token: str) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=SESSION_TTL,
        httponly=True,
        secure=SECURE_COOKIE,
        samesite="Lax",
        path="/",
    )


def clear_session_cookie(response: web.Response) -> None:
    response.del_cookie(SESSION_COOKIE, path="/")


async def create_session(request: web.Request, user_id: int) -> tuple[str, dict]:
    token = new_token()
    csrf = new_token(24)
    await DB.create_web_session(
        token_hash(token), user_id, csrf, client_ip(request), user_agent(request), SESSION_TTL
    )
    return token, {"user_id": user_id, "csrf": csrf}


# ---------------- CSRF ----------------

def csrf_ok(request: web.Request, session: dict, form: dict | None = None) -> bool:
    sent = request.headers.get("X-CSRF-Token") or ""
    if not sent and form is not None:
        sent = str(form.get(CSRF_FIELD) or "")
    return bool(sent) and hmac.compare_digest(sent, str(session.get("csrf") or ""))


def same_origin(request: web.Request) -> bool:
    site = request.headers.get("Sec-Fetch-Site")
    if site and site not in {"same-origin", "none"}:
        return False
    origin = request.headers.get("Origin")
    # Chrome присылает Origin: null, если страница отдаёт Referrer-Policy: no-referrer.
    # CSRF-токен всё равно проверяется отдельно, поэтому null не блокируем.
    if origin and origin != "null":
        host = request.headers.get("Host", "")
        if origin.split("://", 1)[-1] != host:
            return False
    return True


@web.middleware
async def guard_middleware(request: web.Request, handler):
    """Заголовки безопасности + общий rate limit + проверка Origin для POST."""
    path = request.path
    if path.startswith("/static/"):
        response = await handler(request)
        return _secure_headers(response)

    if too_many(request, "all", 300, 60):
        return _secure_headers(web.Response(status=429, text="Слишком много запросов, попробуйте позже."))

    if request.method == "POST" and not same_origin(request):
        return _secure_headers(web.Response(status=403, text="Cross-origin запрос запрещён."))

    try:
        response = await handler(request)
    except web.HTTPException as exc:
        response = exc
    return _secure_headers(response, telegram_webapp=(path == "/verify" and request.method == "GET"))


def _secure_headers(response: web.StreamResponse, *, telegram_webapp: bool = False) -> web.StreamResponse:
    telegram_script = " https://telegram.org/js/telegram-web-app.js" if telegram_webapp else ""
    response.headers["Content-Security-Policy"] = (
        f"default-src 'none'; style-src 'self' 'unsafe-inline'; script-src 'self'{telegram_script}; "
        "img-src 'self' data:; connect-src 'self'; form-action 'self'; "
        "base-uri 'none'; frame-ancestors 'none'"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
    response.headers["Cache-Control"] = "no-store"
    if SECURE_COOKIE:
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


def is_admin(user_id: int) -> bool:
    return user_id in CONFIG.admin_ids
