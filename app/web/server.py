"""Веб-админка PR TRON.

Запуск: python -m app.web.server
Слушает 127.0.0.1:8099, наружу — только через nginx с HTTPS.
Вход: одноразовый код через бота (deep link), сессия в HttpOnly cookie.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import time
from functools import wraps
from typing import Any, Callable

from aiogram import Bot
from aiohttp import web

from ..config import BRAND, CONFIG
from ..db import DB
from ..services import tasks as task_service
from . import security as S
from . import views as V
from .verify import verify_page, verify_script, verify_submit

log = logging.getLogger("prtron.web")

HOST = os.getenv("WEB_HOST", "127.0.0.1")
PORT = int(os.getenv("WEB_PORT", "8099"))
PUBLIC_URL = os.getenv("WEB_PUBLIC_URL", "").rstrip("/")
CODE_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")


def _flash(request: web.Request) -> V.Flash:
    ok, err = request.query.get("ok"), request.query.get("err")
    if ok:
        return ("ok", ok[:300])
    if err:
        return ("err", err[:300])
    return None


def _redirect(path: str, *, ok: str = "", err: str = "") -> web.Response:
    from urllib.parse import quote

    q = ""
    if ok:
        q = "ok=" + quote(ok[:200])
    elif err:
        q = "err=" + quote(err[:200])
    if q:
        path += ("&" if "?" in path else "?") + q
    raise web.HTTPFound(path)


def _render(request: web.Request, page: str, status: int = 200) -> web.Response:
    session = request.get("session") or {}
    csrf = str(session.get("csrf", ""))
    page = page.replace("{csrf}", csrf).replace("{admin_id}", str(session.get("user_id", "")))
    return web.Response(text=page, content_type="text/html", status=status)


def auth(handler: Callable) -> Callable:
    @wraps(handler)
    async def wrapper(request: web.Request) -> web.StreamResponse:
        session = await S.load_session(request)
        if session is None:
            raise web.HTTPFound("/login")
        if not S.is_admin(int(session["user_id"])):
            await DB.delete_web_session(S.token_hash(request.cookies.get(S.SESSION_COOKIE, "")))
            raise web.HTTPFound("/login?err=" + __import__("urllib.parse", fromlist=["quote"]).quote("Доступ запрещён"))
        request["session"] = session
        return await handler(request)

    return wrapper


async def _form(request: web.Request) -> dict[str, str]:
    data = await request.post()
    return {k: str(v) for k, v in data.items()}


def _csrf_or_403(request: web.Request, session: dict, form: dict) -> None:
    if not S.csrf_ok(request, session, form):
        log.warning("csrf fail user=%s ip=%s path=%s", session.get("user_id"), S.client_ip(request), request.path)
        raise web.HTTPForbidden(text="CSRF-токен неверен. Обновите страницу и повторите.")


# ---------------- вход ----------------

async def login_page(request: web.Request) -> web.StreamResponse:
    if await S.load_session(request):
        raise web.HTTPFound("/")
    return web.Response(text=V.login_page(), content_type="text/html")


async def login_start(request: web.Request) -> web.StreamResponse:
    if S.too_many(request, "login_start", 5, 60):
        return web.json_response({"error": "rate"}, status=429)
    code = S.new_token(24)
    await DB.create_login_code(S.token_hash(code), S.client_ip(request), S.user_agent(request), S.LOGIN_CODE_TTL)
    deep_link = f"https://t.me/{CONFIG.username}?start=web_{code}"
    await DB.audit(None, "login.start", target="web", ip=S.client_ip(request), ua=S.user_agent(request))
    return web.json_response({"code": code, "deep_link": deep_link, "ttl": S.LOGIN_CODE_TTL})


async def login_poll(request: web.Request) -> web.StreamResponse:
    code = request.query.get("code", "")
    if not CODE_RE.match(code):
        return web.json_response({"status": "invalid"}, status=400)
    if S.too_many(request, "login_poll", 120, 60):
        return web.json_response({"status": "slow"}, status=429)

    h = S.token_hash(code)
    row = await DB.fetch_one(
        "SELECT * FROM web_login_codes WHERE code_hash=? AND expires_at>=?", (h, int(time.time()))
    )
    if row is None:
        return web.json_response({"status": "expired"})
    if not row["approved_at"]:
        return web.json_response({"status": "pending"})

    taken = await DB.take_login_code(h)
    if taken is None:
        return web.json_response({"status": "expired"})
    user_id = int(taken["user_id"])
    if not S.is_admin(user_id):
        await DB.audit(user_id, "login.denied", target="web", ip=S.client_ip(request), ua=S.user_agent(request))
        return web.json_response({"status": "denied"}, status=403)

    token, _session = await S.create_session(request, user_id)
    await DB.audit(user_id, "login.ok", target="web", ip=S.client_ip(request), ua=S.user_agent(request))
    response = web.json_response({"status": "ok"})
    S.set_session_cookie(response, token)
    log.info("web login ok user=%s ip=%s", user_id, S.client_ip(request))
    return response


async def logout(request: web.Request) -> web.StreamResponse:
    session = await S.load_session(request)
    if session:
        _csrf_or_403(request, session, await _form(request))
        token = request.cookies.get(S.SESSION_COOKIE, "")
        await DB.delete_web_session(S.token_hash(token))
        await DB.audit(int(session["user_id"]), "logout", target="web", ip=S.client_ip(request))
    response = web.HTTPFound("/login")
    S.clear_session_cookie(response)
    raise response


# ---------------- экраны ----------------

@auth
async def dashboard(request: web.Request) -> web.StreamResponse:
    overview = await DB.admin_overview()
    audit = await DB.audit_tail(15)
    return _render(request, V.dashboard(overview, audit, _flash(request)))


@auth
async def users_list(request: web.Request) -> web.StreamResponse:
    q = request.query.get("q", "")
    offset = max(int(request.query.get("offset", "0") or 0), 0)
    rows = await DB.admin_users(q, 50, offset)
    return _render(request, V.users_page(rows, q, offset, _flash(request)))


@auth
async def user_detail(request: web.Request) -> web.StreamResponse:
    uid = int(request.match_info["user_id"])
    user = await DB.get_user(uid)
    if user is None:
        return _render(request, V.message_page("404", "Пользователь не найден"), 404)
    refs = await DB.count_refs(uid)
    subs = await DB.fetch_all(
        "SELECT s.*, t.title, t.kind FROM submissions s JOIN tasks t ON t.id=s.task_id"
        " WHERE s.user_id=? ORDER BY s.id DESC LIMIT 50",
        (uid,),
    )
    logs = await DB.support_log_user(uid, 30)
    return _render(request, V.user_page(dict(user), refs, subs, logs, _flash(request)))


@auth
async def tasks_list(request: web.Request) -> web.StreamResponse:
    status = request.query.get("status", "")
    kind = request.query.get("kind", "")
    rows = await DB.admin_tasks(status or None, kind or None, 100, 0)
    return _render(request, V.tasks_page(rows, status, kind, _flash(request)))


@auth
async def submissions_list(request: web.Request) -> web.StreamResponse:
    rows = await DB.admin_pending_submissions(100)
    return _render(request, V.submissions_page(rows, _flash(request)))


@auth
async def checks_list(request: web.Request) -> web.StreamResponse:
    rows = await DB.admin_checks(100)
    return _render(request, V.checks_page(rows, _flash(request)))


@auth
async def support_list(request: web.Request) -> web.StreamResponse:
    threads = await DB.support_threads(60)
    active_user = None
    logs: list[Any] = []
    uid = request.query.get("user", "")
    if uid.isdigit():
        user = await DB.get_user(int(uid))
        if user:
            active_user = dict(user)
            logs = await DB.support_log_user(int(uid), 60)
    return _render(request, V.support_page(threads, active_user, logs, _flash(request)))


@auth
async def broadcast_page(request: web.Request) -> web.StreamResponse:
    count = await DB.fetch_one("SELECT COUNT(*) c FROM users")
    return _render(request, V.broadcast_page(int(count["c"] if count else 0), flash=_flash(request)))


@auth
async def audit_page(request: web.Request) -> web.StreamResponse:
    rows = await DB.audit_tail(200)
    return _render(request, V.audit_page(rows))


# ---------------- действия ----------------

@auth
async def user_balance(request: web.Request) -> web.StreamResponse:
    session = request["session"]
    form = await _form(request)
    _csrf_or_403(request, session, form)
    uid = int(request.match_info["user_id"])
    try:
        amount = int(form.get("amount", ""))
    except ValueError:
        _redirect(f"/users/{uid}", err="Сумма должна быть числом")
    if amount == 0 or abs(amount) > 100_000_000:
        _redirect(f"/users/{uid}", err="Недопустимая сумма")
    user = await DB.get_user(uid)
    if user is None:
        return _render(request, V.message_page("404", "Пользователь не найден"), 404)
    if int(user["balance"]) + amount < 0:
        _redirect(f"/users/{uid}", err="Баланс не может стать отрицательным")
    await DB.add_balance(uid, amount)
    reason = (form.get("reason") or "").strip()[:200]
    await DB.audit(int(session["user_id"]), "user.balance", target=str(uid),
                   detail=f"{amount:+d}; {reason}", ip=S.client_ip(request), ua=S.user_agent(request))
    try:
        await request.app["bot"].send_message(
            uid, f"Баланс изменён на <b>{amount:+,}</b> {BRAND.currency}.".replace(",", " ")
        )
    except Exception:  # noqa: BLE001
        pass
    _redirect(f"/users/{uid}", ok=f"Баланс изменён на {amount:+d}")


@auth
async def user_ban(request: web.Request) -> web.StreamResponse:
    session = request["session"]
    form = await _form(request)
    _csrf_or_403(request, session, form)
    uid = int(request.match_info["user_id"])
    user = await DB.get_user(uid)
    if user is None:
        return _render(request, V.message_page("404", "Пользователь не найден"), 404)
    value = 0 if user["banned"] else 1
    await DB.set_field(uid, "banned", value)
    await DB.delete_user_sessions(uid)
    await DB.audit(int(session["user_id"]), "user.ban" if value else "user.unban", target=str(uid),
                   ip=S.client_ip(request), ua=S.user_agent(request))
    _redirect(f"/users/{uid}", ok="Пользователь забанен" if value else "Пользователь разбанен")


@auth
async def task_status(request: web.Request) -> web.StreamResponse:
    session = request["session"]
    form = await _form(request)
    _csrf_or_403(request, session, form)
    tid = int(request.match_info["task_id"])
    to = form.get("status", "")
    if to not in {"active", "paused"}:
        _redirect("/tasks", err="Недопустимый статус")
    task = await DB.get_task(tid)
    if task is None:
        return _render(request, V.message_page("404", "Задание не найдено"), 404)
    await DB.set_task_status(tid, to)
    await DB.audit(int(session["user_id"]), "task.status", target=str(tid), detail=to,
                   ip=S.client_ip(request), ua=S.user_agent(request))
    try:
        await request.app["bot"].send_message(
            int(task["owner_id"]),
            f"Задание «{task['title']}» {'поставлено на паузу' if to == 'paused' else 'снова активно'}.",
        )
    except Exception:  # noqa: BLE001
        pass
    _redirect("/tasks", ok="Статус обновлён")


@auth
async def task_delete(request: web.Request) -> web.StreamResponse:
    session = request["session"]
    form = await _form(request)
    _csrf_or_403(request, session, form)
    tid = int(request.match_info["task_id"])
    task = await DB.get_task(tid)
    if task is None:
        return _render(request, V.message_page("404", "Задание не найдено"), 404)
    await DB.set_task_status(tid, "finished")
    await DB.audit(int(session["user_id"]), "task.finish", target=str(tid), detail=str(task["title"])[:120],
                   ip=S.client_ip(request), ua=S.user_agent(request))
    _redirect("/tasks", ok="Задание завершено")


@auth
async def submission_decide(request: web.Request) -> web.StreamResponse:
    session = request["session"]
    form = await _form(request)
    _csrf_or_403(request, session, form)
    sid = int(request.match_info["sub_id"])
    decision = form.get("decision")
    row = await DB.fetch_one(
        "SELECT s.*, t.title, t.kind FROM submissions s JOIN tasks t ON t.id=s.task_id"
        " WHERE s.id=? AND s.status='pending'",
        (sid,),
    )
    if row is None:
        _redirect("/submissions", err="Заявка уже обработана")
    bot: Bot = request.app["bot"]
    actor = int(session["user_id"])
    if decision == "confirm":
        confirmed = await DB.confirm_submission(int(row["task_id"]), int(row["user_id"]))
        if confirmed is None:
            _redirect("/submissions", err="Не удалось подтвердить заявку")
        await task_service.pay_reward(int(row["user_id"]), int(row["reward"]), str(row["kind"]), bot)
        try:
            await bot.send_message(
                int(row["user_id"]),
                f"Задание «{row['title']}» подтверждено. Начислено {int(row['reward']):,} {BRAND.currency}."
                .replace(",", " "),
            )
        except Exception:  # noqa: BLE001
            pass
        await DB.audit(actor, "submission.confirm", target=str(sid), detail=f"user={row['user_id']}",
                       ip=S.client_ip(request), ua=S.user_agent(request))
        _redirect("/submissions", ok="Подтверждено, награда начислена")

    await DB.execute("UPDATE submissions SET status='rejected', decided_at=? WHERE id=?", (int(time.time()), sid))
    await DB.audit(actor, "submission.reject", target=str(sid), detail=f"user={row['user_id']}",
                   ip=S.client_ip(request), ua=S.user_agent(request))
    try:
        await bot.send_message(
            int(row["user_id"]),
            f"Заявка по заданию «{row['title']}» отклонена. Если это ошибка — напишите в поддержку.",
        )
    except Exception:  # noqa: BLE001
        pass
    _redirect("/submissions", ok="Заявка отклонена")


@auth
async def check_close(request: web.Request) -> web.StreamResponse:
    session = request["session"]
    form = await _form(request)
    _csrf_or_403(request, session, form)
    cid = int(request.match_info["check_id"])
    await DB.execute("UPDATE checks SET qty=claimed WHERE id=?", (cid,))
    await DB.audit(int(session["user_id"]), "check.close", target=str(cid),
                   ip=S.client_ip(request), ua=S.user_agent(request))
    _redirect("/checks", ok="Чек закрыт")


@auth
async def support_reply(request: web.Request) -> web.StreamResponse:
    session = request["session"]
    form = await _form(request)
    _csrf_or_403(request, session, form)
    uid = int(request.match_info["user_id"])
    text = (form.get("text") or "").strip()
    if not text:
        _redirect(f"/support?user={uid}", err="Пустой ответ")
    bot: Bot = request.app.get("help_bot") or request.app["bot"]
    actor = int(session["user_id"])
    try:
        await bot.send_message(uid, text)
    except Exception as exc:  # noqa: BLE001
        log.warning("support reply failed user=%s: %s", uid, exc)
        _redirect(f"/support?user={uid}", err="Не доставлено: пользователь заблокировал бота")
    await DB.support_log_add(uid, "out", text, actor)
    await DB.audit(actor, "support.reply", target=str(uid), detail=text[:120],
                   ip=S.client_ip(request), ua=S.user_agent(request))
    _redirect(f"/support?user={uid}", ok="Ответ отправлен")


@auth
async def broadcast_send(request: web.Request) -> web.StreamResponse:
    session = request["session"]
    form = await _form(request)
    _csrf_or_403(request, session, form)
    if form.get("confirm") != "1":
        _redirect("/broadcast", err="Нужно подтверждение")
    text = (form.get("text") or "").strip()
    if not text:
        _redirect("/broadcast", err="Пустой текст")
    if len(text) > 4000:
        _redirect("/broadcast", err="Слишком длинный текст (максимум 4000)")
    bot: Bot = request.app["bot"]
    ids = await DB.all_user_ids()
    sent = failed = 0
    for uid in ids:
        try:
            await bot.send_message(uid, text, parse_mode="HTML", disable_web_page_preview=True)
            sent += 1
        except Exception:  # noqa: BLE001
            failed += 1
        await asyncio.sleep(0.03)
    await DB.audit(int(session["user_id"]), "broadcast", target="all",
                   detail=f"sent={sent} failed={failed}", ip=S.client_ip(request), ua=S.user_agent(request))
    count = await DB.fetch_one("SELECT COUNT(*) c FROM users")
    return _render(
        request,
        V.broadcast_page(int(count["c"] if count else 0), sent, len(ids), ("ok", f"Ошибок доставки: {failed}")),
    )


# ---------------- статика и служебное ----------------

LOGIN_JS = """
(() => {
  const box = document.getElementById('box');
  const go = document.getElementById('go');
  function say(t){
    let p = document.getElementById('status');
    if (!p) { p = document.createElement('p'); p.id='status'; p.className='muted'; box.appendChild(p); }
    p.textContent = t;
  }
  function poll(code, left){
    if (left <= 0) { say('Код истёк. Нажмите кнопку ещё раз.'); go.disabled = false; return; }
    fetch('/login/poll?code=' + encodeURIComponent(code), {cache:'no-store'})
      .then(r => r.json())
      .then(d => {
        if (d.status === 'ok') { location.href = '/'; return; }
        if (d.status === 'expired') { say('Код истёк или уже использован.'); go.disabled = false; return; }
        if (d.status === 'denied') { say('Доступ запрещён: вы не администратор.'); go.disabled = false; return; }
        setTimeout(() => poll(code, left - 2), 2000);
      })
      .catch(() => setTimeout(() => poll(code, left - 2), 3000));
  }
  go.addEventListener('click', () => {
    go.disabled = true; say('Создаю код…');
    fetch('/login/start', {method:'POST'})
      .then(r => { if (!r.ok) throw new Error('rate'); return r.json(); })
      .then(d => {
        const a = document.createElement('a');
        a.href = d.deep_link; a.target = '_blank'; a.rel = 'noreferrer';
        a.textContent = 'Открыть бота и подтвердить вход';
        a.style.cssText = 'display:inline-block;margin:10px 0;font-weight:700';
        box.appendChild(a);
        say('Откройте бота, нажмите «Запустить» — страница войдёт сама.');
        poll(d.code, d.ttl);
      })
      .catch(() => { say('Слишком часто. Подождите минуту.'); go.disabled = false; });
  });
})();
"""


async def static_login_js(request: web.Request) -> web.StreamResponse:
    return web.Response(text=LOGIN_JS, content_type="application/javascript")


async def healthz(request: web.Request) -> web.StreamResponse:
    return web.Response(text="ok")


async def on_startup(app: web.Application) -> None:
    await DB.init()
    app["bot"] = Bot(token=CONFIG.token)
    app["help_bot"] = Bot(token=CONFIG.help_token) if CONFIG.help_token else None
    log.info("admin panel started on %s:%s (admins=%s)", HOST, PORT, CONFIG.admin_ids)


async def on_cleanup(app: web.Application) -> None:
    for key in ("bot", "help_bot"):
        bot = app.get(key)
        if bot is not None:
            await bot.session.close()


def create_app() -> web.Application:
    app = web.Application(middlewares=[S.guard_middleware], client_max_size=64 * 1024)
    app.router.add_get("/healthz", healthz)
    app.router.add_get("/static/login.js", static_login_js)
    app.router.add_get("/verify", verify_page)
    app.router.add_post("/verify", verify_submit)
    app.router.add_get("/static/verify.js", verify_script)
    app.router.add_get("/login", login_page)
    app.router.add_post("/login/start", login_start)
    app.router.add_get("/login/poll", login_poll)
    app.router.add_post("/logout", logout)

    app.router.add_get("/", dashboard)
    app.router.add_get("/users", users_list)
    app.router.add_get("/users/{user_id}", user_detail)
    app.router.add_post("/users/{user_id}/balance", user_balance)
    app.router.add_post("/users/{user_id}/ban", user_ban)
    app.router.add_get("/tasks", tasks_list)
    app.router.add_post("/tasks/{task_id}/status", task_status)
    app.router.add_post("/tasks/{task_id}/delete", task_delete)
    app.router.add_get("/submissions", submissions_list)
    app.router.add_post("/submissions/{sub_id}/decide", submission_decide)
    app.router.add_get("/checks", checks_list)
    app.router.add_post("/checks/{check_id}/close", check_close)
    app.router.add_get("/support", support_list)
    app.router.add_post("/support/{user_id}/reply", support_reply)
    app.router.add_get("/broadcast", broadcast_page)
    app.router.add_post("/broadcast", broadcast_send)
    app.router.add_get("/audit", audit_page)

    app.on_startup.append(on_startup)
    app.on_cleanup.append(on_cleanup)
    return app


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    web.run_app(create_app(), host=HOST, port=PORT, access_log=None, print=None)


if __name__ == "__main__":
    main()
