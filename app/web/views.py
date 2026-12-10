"""HTML-представления админки. Без шаблонизатора: только escape + f-строки.

Все формы содержат плейсхолдер {csrf}, который сервер заменяет на токен сессии.
"""
from __future__ import annotations

import html
import time
from typing import Any, Iterable, Mapping

from ..config import BRAND
from ..texts import CATEGORIES, fmt
from ..services import wallet

Flash = tuple[str, str] | None

CSS = """
:root{--bg:#0b1220;--card:#111c2e;--line:#1e2e45;--text:#e8eef7;--dim:#8ea3bf;
--accent:#10b981;--accent2:#059669;--danger:#ef4444;--warn:#f59e0b}
*{box-sizing:border-box}
body{margin:0;font:15px/1.5 -apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif;
background:var(--bg);color:var(--text)}
a{color:var(--accent);text-decoration:none}
a:hover{text-decoration:underline}
header{display:flex;align-items:center;gap:18px;padding:14px 22px;background:#0e1727;
border-bottom:1px solid var(--line);position:sticky;top:0;z-index:5;flex-wrap:wrap}
header .brand{font-weight:700;letter-spacing:.5px}
header .brand span{color:var(--accent)}
nav{display:flex;gap:14px;flex-wrap:wrap;font-size:14px}
nav a{color:var(--dim)} nav a.on{color:var(--text);border-bottom:2px solid var(--accent)}
main{max-width:1180px;margin:0 auto;padding:22px}
h1{font-size:22px;margin:0 0 18px}
h2{font-size:17px;margin:22px 0 10px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:14px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px}
.card .k{color:var(--dim);font-size:13px}
.card .v{font-size:24px;font-weight:700;margin-top:4px}
table{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--line);
border-radius:14px;overflow:hidden}
th,td{padding:10px 12px;text-align:left;border-bottom:1px solid var(--line);font-size:14px;vertical-align:top}
th{color:var(--dim);font-weight:600;background:#0f1a2b}
tr:last-child td{border-bottom:none}
tr:hover td{background:#132238}
input,select,textarea,button{font:inherit}
input[type=text],input[type=number],input[type=password],select,textarea{background:#0c1626;color:var(--text);
border:1px solid var(--line);border-radius:10px;padding:9px 11px;width:100%}
button{background:var(--accent);color:#04150f;border:0;border-radius:10px;padding:9px 14px;
font-weight:700;cursor:pointer}
button.ghost{background:#16263c;color:var(--text);border:1px solid var(--line)}
button.danger{background:var(--danger);color:#fff}
.row{display:flex;gap:10px;align-items:center;flex-wrap:wrap}
.muted{color:var(--dim);font-size:13px}
.pill{display:inline-block;padding:2px 9px;border-radius:999px;font-size:12px;font-weight:700}
.pill.ok{background:#0c3b2b;color:#34d399}.pill.wait{background:#3d2f0b;color:#fbbf24}
.pill.bad{background:#3b1414;color:#f87171}.pill.off{background:#1c2939;color:#93a4bb}
.form{display:grid;gap:10px;max-width:460px}
.msg{padding:10px 14px;border-radius:10px;margin-bottom:16px;font-size:14px}
.msg.ok{background:#0c3b2b;color:#a7f3d0}.msg.err{background:#3b1414;color:#fecaca}
.chat{display:grid;gap:8px;margin:12px 0}
.bubble{max-width:80%;padding:9px 12px;border-radius:12px;font-size:14px;white-space:pre-wrap}
.bubble.in{background:#16263c;justify-self:start}
.bubble.out{background:#0c3b2b;justify-self:end}
.bubble .t{display:block;font-size:11px;color:var(--dim);margin-top:4px}
.login{min-height:100vh;display:grid;place-items:center;padding:20px}
.login .card{width:min(430px,100%);text-align:center;padding:34px}
.login h1{font-size:24px}
code{background:#0c1626;padding:2px 6px;border-radius:6px}
"""


def esc(value: Any) -> str:
    return html.escape("" if value is None else str(value))


def ts(value: Any) -> str:
    try:
        return time.strftime("%d.%m %H:%M", time.localtime(int(value)))
    except (TypeError, ValueError, OSError):
        return "—"


def _flash(flash: Flash) -> str:
    if not flash:
        return ""
    kind, text = flash
    cls = "ok" if kind == "ok" else "err"
    return f'<div class="msg {cls}">{esc(text)}</div>'


def layout(
    title: str,
    body: str,
    *,
    active: str = "",
    session: Mapping[str, Any] | None = None,
    flash: Flash = None,
) -> str:
    nav_items = [
        ("/", "Обзор", "dash"),
        ("/users", "Пользователи", "users"),
        ("/tasks", "Задания", "tasks"),
        ("/submissions", "Заявки", "subs"),
        ("/checks", "Чеки", "checks"),
        ("/support", "Поддержка", "support"),
        ("/broadcast", "Рассылка", "bcast"),
        ("/audit", "Аудит", "audit"),
    ]
    nav = "".join(
        f'<a href="{esc(href)}" class="{"on" if key == active else ""}">{esc(label)}</a>'
        for href, label, key in nav_items
    )
    user = (
        '<form method="post" action="/logout" class="row" style="margin-left:auto">'
        '<input type="hidden" name="_csrf" value="{csrf}">'
        '<span class="muted">id {admin_id}</span>'
        '<button class="ghost" type="submit">Выйти</button></form>'
    )
    return f"""<!doctype html><html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)} — {esc(BRAND.name)}</title><style>{CSS}</style></head><body>
<header><div class="brand">PR <span>TRON</span> · админка</div><nav>{nav}</nav>{user}</header>
<main>{_flash(flash)}{body}</main></body></html>"""


def login_page(error: str = "") -> str:
    err = f'<div class="msg err">{esc(error)}</div>' if error else ""
    return f"""<!doctype html><html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Вход — PR TRON</title><style>{CSS}</style></head>
<body><div class="login"><div class="card">
<div class="brand" style="font-size:15px;color:#8ea3bf">PR <span style="color:#10b981">TRON</span></div>
<h1>Вход в админку</h1>
{err}
<p class="muted">Без пароля: подтверждение приходит в Telegram,<br>страница входит сама.</p>
<div id="box" style="margin-top:18px"><button id="go" type="button">Войти через Telegram</button></div>
<p class="muted" style="margin-top:18px">Доступ только для администраторов бота.</p>
</div></div>
<script src="/static/login.js"></script></body></html>"""


def badge(status: str) -> str:
    mapping = {
        "active": ("ok", "активно"),
        "paused": ("off", "пауза"),
        "finished": ("off", "завершено"),
        "moderation": ("wait", "модерация"),
        "pending": ("wait", "ожидает"),
        "confirmed": ("ok", "подтверждено"),
        "rejected": ("bad", "отклонено"),
        "paid": ("ok", "оплачено"),
    }
    cls, label = mapping.get(status, ("off", status))
    return f'<span class="pill {cls}">{esc(label)}</span>'


def dashboard(overview: Mapping[str, int], audit_rows: Iterable[Mapping[str, Any]], flash: Flash = None) -> str:
    cards = [
        ("Пользователей", overview.get("users", 0)),
        ("Баланс всех", f"{fmt(overview.get('balance', 0))} {BRAND.currency}"),
        ("Активных заданий", overview.get("tasks_active", 0)),
        ("Заявок на проверку", overview.get("pending", 0)),
        ("Обращений", overview.get("support", 0)),
        ("Чеков", overview.get("checks", 0)),
        ("Забанено", overview.get("banned", 0)),
        ("Всего заданий", overview.get("tasks_all", 0)),
    ]
    grid = "".join(
        f'<div class="card"><div class="k">{esc(k)}</div><div class="v">{esc(v)}</div></div>'
        for k, v in cards
    )
    rows = "".join(
        f"<tr><td>{esc(ts(r['created_at']))}</td><td>{esc(r['actor_id'])}</td>"
        f"<td>{esc(r['action'])}</td><td>{esc(r['target'])}</td>"
        f"<td class='muted'>{esc(r['detail'])}</td></tr>"
        for r in audit_rows
    ) or "<tr><td colspan='5' class='muted'>Пока пусто</td></tr>"
    return layout(
        "Обзор",
        f"""<h1>Обзор</h1><div class="grid">{grid}</div>
<h2>Последние действия</h2>
<table><tr><th>Когда</th><th>Кто</th><th>Действие</th><th>Объект</th><th>Детали</th></tr>{rows}</table>""",
        active="dash",
        flash=flash,
    )


def users_page(
    rows: Iterable[Mapping[str, Any]], query: str, offset: int, flash: Flash = None
) -> str:
    rows = list(rows)
    trs = ""
    for r in rows:
        trs += (
            f"<tr><td><a href='/users/{esc(r['id'])}'>{esc(r['id'])}</a></td>"
            f"<td>{esc(r['username'] or '—')}</td><td>{esc(r['first_name'] or '—')}</td>"
            f"<td>{esc(fmt(r['balance']))}</td><td>{esc(r['xp'])}</td>"
            f"<td>{esc(ts(r['created_at']))}</td><td>{'да' if r['banned'] else '—'}</td></tr>"
        )
    if not trs:
        trs = "<tr><td colspan='7' class='muted'>Ничего не найдено</td></tr>"
    nav = ""
    if offset:
        nav += (f'<a class="muted" href="/users?q={esc(query)}&offset={max(offset - 50, 0)}">← назад</a>')
    if len(rows) >= 50:
        nav += (f'<a class="muted" href="/users?q={esc(query)}&offset={offset + 50}">вперёд →</a>')
    body = f"""<h1>Пользователи</h1>
<form method="get" action="/users" class="row" style="margin-bottom:14px">
<input type="text" name="q" value="{esc(query)}" placeholder="id, @username или имя" style="max-width:340px">
<button type="submit">Найти</button></form>
<table><tr><th>ID</th><th>Username</th><th>Имя</th><th>Баланс</th><th>XP</th>
<th>Регистрация</th><th>Бан</th></tr>{trs}</table>
<div class="row" style="margin-top:12px;gap:18px">{nav}</div>"""
    return layout("Пользователи", body, active="users", flash=flash)


def user_page(
    user: Mapping[str, Any],
    refs: int,
    subs: Iterable[Mapping[str, Any]],
    logs: Iterable[Mapping[str, Any]],
    flash: Flash = None,
) -> str:
    uid = user["id"]
    sub_rows = "".join(
        f"<tr><td>{esc(s['task_id'])}</td><td>{esc(s['title'])}</td>"
        f"<td>{esc(CATEGORIES.get(s['kind'], ('', s['kind']))[1])}</td>"
        f"<td>{esc(fmt(s['reward']))}</td><td>{badge(s['status'])}</td>"
        f"<td class='muted'>{esc(ts(s['created_at']))}</td></tr>"
        for s in subs
    ) or "<tr><td colspan='6' class='muted'>Выполнений нет</td></tr>"
    msgs = ""
    for r in logs:
        cls = "out" if r["direction"] == "out" else "in"
        msgs += f'<div class="bubble {cls}">{esc(r["text"])}<span class="t">{esc(ts(r["created_at"]))}</span></div>'
    body = f"""<h1>{esc(user['first_name'] or 'Пользователь')} <span class="muted">#{esc(uid)}</span></h1>
<div class="grid">
<div class="card"><div class="k">Баланс</div><div class="v">{esc(wallet.fmt_balance(int(uid), int(user['balance'])))}</div></div>
<div class="card"><div class="k">XP</div><div class="v">{esc(user['xp'])}</div></div>
<div class="card"><div class="k">Рефералов</div><div class="v">{esc(refs)}</div></div>
<div class="card"><div class="k">Статус</div><div class="v">{'забанен' if user['banned'] else 'активен'}</div></div>
</div>
<h2>Изменить баланс</h2>
<form method="post" action="/users/{esc(uid)}/balance" class="form">
<input type="hidden" name="_csrf" value="{{csrf}}">
<div class="row"><input type="number" name="amount" placeholder="5000 или -5000" required>
<input type="text" name="reason" placeholder="причина (в аудит)" required></div>
<button type="submit">Применить</button></form>
<h2>Доступ</h2>
<form method="post" action="/users/{esc(uid)}/ban">
<input type="hidden" name="_csrf" value="{{csrf}}">
<button class="{'ghost' if user['banned'] else 'danger'}" type="submit">
{'Разбанить' if user['banned'] else 'Забанить'}</button></form>
<h2>Выполнения</h2>
<table><tr><th>Задание</th><th>Название</th><th>Тип</th><th>Награда</th>
<th>Статус</th><th>Когда</th></tr>{sub_rows}</table>
<h2>Переписка</h2><div class="chat">{msgs or '<div class="muted">Обращений не было</div>'}</div>"""
    if msgs:
        body += f"""<form method="post" action="/support/{esc(uid)}/reply" class="form">
<input type="hidden" name="_csrf" value="{{csrf}}">
<textarea name="text" rows="3" placeholder="Ответ пользователю" required></textarea>
<button type="submit">Отправить в Telegram</button></form>"""
    return layout(f"Пользователь {uid}", body, active="users", flash=flash)


def tasks_page(
    rows: Iterable[Mapping[str, Any]], status: str, kind: str, flash: Flash = None
) -> str:
    def opt(value: str, label: str, current: str) -> str:
        sel = " selected" if value == current else ""
        return f'<option value="{esc(value)}"{sel}>{esc(label)}</option>'

    filters = (
        '<form method="get" action="/tasks" class="row" style="margin-bottom:14px">'
        f'<select name="status" style="max-width:190px">{opt("", "любой статус", status)}'
        f'{opt("active", "активные", status)}{opt("paused", "пауза", status)}'
        f'{opt("moderation", "модерация", status)}{opt("finished", "завершённые", status)}</select>'
        f'<select name="kind" style="max-width:170px">{opt("", "любой тип", kind)}'
        + "".join(opt(k, k, kind) for k in CATEGORIES)
        + '</select><button type="submit">Фильтр</button></form>'
    )
    trs = ""
    for r in rows:
        to = "paused" if r["status"] == "active" else "active"
        label = "Пауза" if to == "paused" else "Запустить"
        trs += (
            f"<tr><td>{esc(r['id'])}</td><td>{esc(r['kind'])}</td>"
            f"<td>{esc(r['title'][:40])}</td><td>{esc(fmt(r['price']))}</td>"
            f"<td>{esc(r['done'])}/{esc(r['qty'])}</td><td>{badge(r['status'])}</td>"
            f"<td>{esc(r['owner_username'] or r['owner_id'])}</td><td><div class='row'>"
            f"<form method='post' action='/tasks/{esc(r['id'])}/status'>"
            f"<input type='hidden' name='_csrf' value='{{csrf}}'>"
            f"<input type='hidden' name='status' value='{to}'>"
            f"<button class='ghost' type='submit'>{label}</button></form>"
            f"<form method='post' action='/tasks/{esc(r['id'])}/delete' "
            f"onsubmit=\"return confirm('Завершить задание?')\">"
            f"<input type='hidden' name='_csrf' value='{{csrf}}'>"
            f"<button class='danger' type='submit'>Завершить</button></form>"
            "</div></td></tr>"
        )
    if not trs:
        trs = "<tr><td colspan='8' class='muted'>Заданий нет</td></tr>"
    return layout(
        "Задания",
        f"""<h1>Задания</h1>{filters}
<table><tr><th>ID</th><th>Тип</th><th>Название</th><th>Цена</th><th>Выполнено</th>
<th>Статус</th><th>Владелец</th><th></th></tr>{trs}</table>""",
        active="tasks",
        flash=flash,
    )


def submissions_page(rows: Iterable[Mapping[str, Any]], flash: Flash = None) -> str:
    trs = ""
    for r in rows:
        trs += (
            f"<tr><td>{esc(r['id'])}</td><td>{esc(r['kind'])}</td>"
            f"<td><a href='/users/{esc(r['user_id'])}'>{esc(r['username'] or r['user_id'])}</a></td>"
            f"<td>{esc(r['title'][:40])}</td><td>{esc(fmt(r['price']))}</td>"
            f"<td class='muted'>{esc(ts(r['created_at']))}</td><td><div class='row'>"
            f"<form method='post' action='/submissions/{esc(r['id'])}/decide'>"
            f"<input type='hidden' name='_csrf' value='{{csrf}}'>"
            f"<input type='hidden' name='decision' value='confirm'>"
            f"<button type='submit'>Подтвердить</button></form>"
            f"<form method='post' action='/submissions/{esc(r['id'])}/decide'>"
            f"<input type='hidden' name='_csrf' value='{{csrf}}'>"
            f"<input type='hidden' name='decision' value='reject'>"
            f"<button class='danger' type='submit'>Отклонить</button></form>"
            "</div></td></tr>"
        )
    if not trs:
        trs = "<tr><td colspan='7' class='muted'>Заявок на проверку нет</td></tr>"
    return layout(
        "Заявки",
        """<h1>Заявки на проверку</h1>
<p class="muted">Подтверждение начисляет награду исполнителю и засчитывает выполнение.</p>
<table><tr><th>ID</th><th>Тип</th><th>Исполнитель</th><th>Задание</th><th>Награда</th>
<th>Когда</th><th></th></tr>"""
        + trs
        + "</table>",
        active="subs",
        flash=flash,
    )


def checks_page(rows: Iterable[Mapping[str, Any]], flash: Flash = None) -> str:
    trs = ""
    for r in rows:
        left = max(int(r["qty"]) - int(r["claimed"]), 0)
        action = (
            f"<form method='post' action='/checks/{esc(r['id'])}/close'>"
            f"<input type='hidden' name='_csrf' value='{{csrf}}'>"
            f"<button class='ghost' type='submit'>Закрыть</button></form>"
            if left
            else "<span class='muted'>выбран</span>"
        )
        trs += (
            f"<tr><td>{esc(r['id'])}</td><td><code>{esc(str(r['code'])[:10])}…</code></td>"
            f"<td>{esc(r['username'] or r['owner_id'])}</td><td>{esc(fmt(r['amount']))}</td>"
            f"<td>{esc(r['claimed'])}/{esc(r['qty'])}</td><td>{esc(fmt(r['per_user']))}</td>"
            f"<td class='muted'>{esc(ts(r['created_at']))}</td><td>{action}</td></tr>"
        )
    if not trs:
        trs = "<tr><td colspan='7' class='muted'>Чеков нет</td></tr>"
    return layout(
        "Чеки",
        """<h1>Чеки</h1>
<table><tr><th>ID</th><th>Код</th><th>Владелец</th><th>Сумма</th><th>Выбрано</th>
<th>На человека</th><th>Создан</th><th></th></tr>"""
        + trs
        + "</table>",
        active="checks",
        flash=flash,
    )


def support_page(
    threads: Iterable[Mapping[str, Any]],
    active_user: Mapping[str, Any] | None,
    logs: Iterable[Mapping[str, Any]],
    flash: Flash = None,
) -> str:
    trs = ""
    for t in threads:
        cls = "on" if active_user and int(t["user_id"]) == int(active_user["id"]) else ""
        trs += (
            f"<tr><td><a class='{cls}' href='/support?user={esc(t['user_id'])}'>"
            f"{esc(t['username'] or t['first_name'] or t['user_id'])}</a></td>"
            f"<td>{esc(t['user_id'])}</td><td class='muted'>{esc(ts(t['last_at']))}</td></tr>"
        )
    if not trs:
        trs = "<tr><td colspan='3' class='muted'>Обращений нет</td></tr>"
    right = '<div class="muted">Выберите обращение слева</div>'
    if active_user:
        chat = ""
        for r in logs:
            cls = "out" if r["direction"] == "out" else "in"
            chat += f'<div class="bubble {cls}">{esc(r["text"])}<span class="t">{esc(ts(r["created_at"]))}</span></div>'
        right = (
            f"<h2 style='margin-top:0'>{esc(active_user['first_name'] or '')} · "
            f"{esc(active_user['username'] or active_user['id'])}</h2>"
            f'<div class="chat">{chat}</div>'
            f"<form method='post' action='/support/{esc(active_user['id'])}/reply' class='form'>"
            f"<input type='hidden' name='_csrf' value='{{csrf}}'>"
            "<textarea name='text' rows='3' placeholder='Ответ пользователю' required></textarea>"
            "<button type='submit'>Отправить</button></form>"
        )
    return layout(
        "Поддержка",
        f"""<h1>Поддержка</h1>
<div style="display:grid;grid-template-columns:320px 1fr;gap:18px;align-items:start">
<div><table><tr><th>Кто</th><th>ID</th><th>Когда</th></tr>{trs}</table></div>
<div class="card">{right}</div></div>""",
        active="support",
        flash=flash,
    )


def broadcast_page(
    users: int, sent: int | None = None, total: int | None = None, flash: Flash = None
) -> str:
    result = ""
    if sent is not None:
        result = (
            f'<div class="msg ok">Отправлено {esc(sent)} из {esc(total or 0)}.</div>'
        )
    return layout(
        "Рассылка",
        f"""<h1>Рассылка</h1>{result}
<div class="card" style="margin-bottom:16px;max-width:460px">
<div class="k">Получателей</div><div class="v">{esc(fmt(users))}</div>
<p class="muted">Отправка последовательная, ~30 сообщений в секунду.
Поддерживается HTML-разметка Telegram.</p></div>
<form method="post" action="/broadcast" class="form" style="max-width:640px">
<input type="hidden" name="_csrf" value="{{csrf}}">
<textarea name="text" rows="6" required placeholder="Текст рассылки"></textarea>
<label class="row"><input type="checkbox" name="confirm" value="1" required style="width:auto">
<span class="muted">Подтверждаю отправку всем пользователям</span></label>
<button type="submit">Отправить</button></form>""",
        active="bcast",
        flash=flash,
    )


def audit_page(rows: Iterable[Mapping[str, Any]]) -> str:
    trs = ""
    for r in rows:
        trs += (
            f"<tr><td>{esc(ts(r['created_at']))}</td><td>{esc(r['id'])}</td>"
            f"<td>{esc(r['actor_id'])}</td><td>{esc(r['action'])}</td><td>{esc(r['target'])}</td>"
            f"<td class='muted'>{esc(r['detail'])}</td><td class='muted'>{esc(r['ip'] or '')}</td></tr>"
        )
    if not trs:
        trs = "<tr><td colspan='7' class='muted'>Пусто</td></tr>"
    return layout(
        "Аудит",
        "<h1>Аудит</h1><table><tr><th>Когда</th><th>ID</th><th>Кто</th><th>Действие</th>"
        f"<th>Объект</th><th>Детали</th><th>IP</th></tr>{trs}</table>",
        active="audit",
    )


def message_page(title: str, text: str) -> str:
    return layout(title, f'<div class="card"><h1 style="margin-top:0">{esc(title)}</h1><p>{esc(text)}</p></div>')
