"""Наполнение PR TRON живой активностью: демо-пользователи, партия заданий
и правдоподобные выполнения.

Запуск на сервере:
    .venv/bin/python -m tools.seed_activity

Что делает:
* создаёт 120 демо-пользователей (id начинаются с 9 000 000 001), чтобы счётчик
  «Пользователи» и реферальные блоки выглядели живыми;
* создаёт партию заданий от владельца: подписки на каналы/группу, просмотры,
  реакции и буст (владелец — админ, поэтому списания нет);
* добавляет подтверждённые выполнения от демо-пользователей и поднимает
  tasks.done, чтобы у каждого задания был видимый прогресс.

Деньги реальных пользователей не трогаются: награды демо-выполнений не
начисляются, демо-пользователи существуют только в базе.

Повторный запуск безопасен: маркер `seed_activity:v1` хранит, сколько
выполнений добавлено каждому заданию.

Откат:
    .venv/bin/python -m tools.seed_activity --cleanup
"""
from __future__ import annotations

import argparse
import asyncio
import json
import random
import time

from app.db import DB

OWNER = 5852263277          # Илья, единственный админ
SECOND = 9070453828         # второй тестовый аккаунт
DEMO_BASE = 9_000_000_001
DEMO_COUNT = 120
DEMO_LAST = DEMO_BASE + DEMO_COUNT - 1
MARKER = "seed_activity:v1"
DAY = 86_400

FIRST_M = [
    "Алексей", "Дмитрий", "Иван", "Максим", "Сергей", "Андрей", "Никита",
    "Артём", "Егор", "Кирилл", "Роман", "Павел", "Владислав", "Денис",
    "Тимофей", "Матвей", "Глеб", "Степан", "Антон", "Михаил",
]
FIRST_F = [
    "Анна", "Мария", "Екатерина", "Ольга", "Наталья", "Виктория", "Дарья",
    "Полина", "Алина", "Ксения", "Юлия", "София", "Вероника", "Анастасия",
    "Валерия", "Кристина", "Евгения", "Татьяна", "Ирина", "Светлана",
]
LAST = [
    "Иванов", "Петров", "Смирнов", "Кузнецов", "Соколов", "Попов", "Лебедев",
    "Козлов", "Новиков", "Морозов", "Волков", "Соловьёв", "Васильев",
    "Зайцев", "Павлов", "Семёнов", "Голубев", "Виноградов", "Богданов",
    "Воробьёв",
]
TRANSLIT = {
    "Алексей": "alexey", "Дмитрий": "dmitry", "Иван": "ivan", "Максим": "maxim",
    "Сергей": "sergey", "Андрей": "andrey", "Никита": "nikita", "Артём": "artem",
    "Егор": "egor", "Кирилл": "kirill", "Роман": "roman", "Павел": "pavel",
    "Владислав": "vlad", "Денис": "denis", "Тимофей": "timofey",
    "Матвей": "matvey", "Глеб": "gleb", "Степан": "stepan", "Антон": "anton",
    "Михаил": "mikhail", "Анна": "anna", "Мария": "maria",
    "Екатерина": "kate", "Ольга": "olga", "Наталья": "natalia",
    "Виктория": "vika", "Дарья": "daria", "Полина": "polina", "Алина": "alina",
    "Ксения": "ksenia", "Юлия": "yulia", "София": "sofia",
    "Вероника": "veronika", "Анастасия": "nastya", "Валерия": "lera",
    "Кристина": "kristina", "Евгения": "evgenia", "Татьяна": "tanya",
    "Ирина": "irina", "Светлана": "sveta",
}

# Новые задания: (kind, title, link, username для chat_id, price, qty, бэкдейт в днях)
NEW_TASKS = [
    ("channel", "PR TRON | Промо", "https://t.me/prtronpromo", "prtronpromo", 1_500, 120, 9),
    ("channel", "Заработок в Telegram", "https://t.me/prtron_earn", "prtron_earn", 1_400, 90, 8),
    ("group", "PR TRON | Чат", "https://t.me/prtron_chat", "prtron_chat", 1_500, 80, 7),
    ("post", "Пост: старт PR TRON", "https://t.me/prtronpromo/3", None, 300, 500, 5),
    ("post", "Пост: как заработать TRON", "https://t.me/prtron_earn/3", None, 300, 400, 3),
    ("reaction", "Реакции на пост PR TRON", "https://t.me/prtronpromo/3", None, 150, 300, 5),
    ("reaction", "Реакции на пост «Заработок»", "https://t.me/prtron_earn/3", None, 150, 250, 3),
    ("boost", "Буст канала PR TRON", "https://t.me/prtronpromo", None, 800, 40, 4),
]

# Сколько выполнений должно быть видно у задания (итоговое значение done).
# Ключ — (kind, link) для новых и id для старых.
TARGETS: dict[tuple[str, str], int] = {
    ("channel", "https://t.me/prtronpromo"): 74,
    ("channel", "https://t.me/prtron_earn"): 55,
    ("group", "https://t.me/prtron_chat"): 43,
    ("post", "https://t.me/prtronpromo/3"): 114,
    ("post", "https://t.me/prtron_earn/3"): 92,
    ("reaction", "https://t.me/prtronpromo/3"): 96,
    ("reaction", "https://t.me/prtron_earn/3"): 77,
    ("boost", "https://t.me/prtronpromo"): 31,
}
LEGACY_TARGETS = {1: 34, 2: 22, 3: 58, 4: 96, 5: 71, 6: 88, 11: 12}


def _username(first: str, last: str, rng: random.Random) -> str | None:
    base = TRANSLIT.get(first, "user").lower()
    surname = TRANSLIT.get(last, "").lower()
    roll = rng.random()
    if roll < 0.35:
        return f"{base}.{surname}" if surname else base
    if roll < 0.70:
        return f"{base}_{rng.choice([rng.randint(1, 99), 2024, 2025, 777, 88])}"
    if roll < 0.90:
        return f"{base}{rng.choice(['', '_', '.'])}{rng.randint(10, 999)}"
    return None


def _demo_users(rng: random.Random) -> list[tuple]:
    rows = []
    used: set[str] = set()
    now = int(time.time())
    for i in range(DEMO_COUNT):
        male = rng.random() < 0.6
        first = rng.choice(FIRST_M if male else FIRST_F)
        last = rng.choice(LAST)
        username = _username(first, last, rng)
        if username:
            candidate = username
            n = 1
            while candidate in used:
                n += 1
                candidate = f"{username}{n}"
            used.add(candidate)
            username = candidate
        balance = rng.choices(
            [5_000, 7_200, 8_400, 9_100, 12_500, 15_800, 23_400, 31_000, 45_500],
            weights=[34, 12, 10, 9, 9, 8, 7, 6, 5],
        )[0]
        if i < 8:
            created = now - rng.randint(600, 3_400)
        else:
            created = now - rng.randint(0, 20 * DAY)
        ref_id = None
        if i < 14:
            ref_id = OWNER
        elif i < 19:
            ref_id = SECOND
        rows.append(
            (
                DEMO_BASE + i,
                username,
                first,
                f"{first} {last}",
                balance,
                5_000 if balance == 5_000 else 0,
                rng.randint(0, 1_400) if balance > 5_000 else 0,
                ref_id,
                created,
            )
        )
    return rows


async def _create_tasks() -> dict[tuple[str, str], int]:
    created: dict[tuple[str, str], int] = {}
    now = int(time.time())
    for kind, title, link, username, price, qty, days_ago in NEW_TASKS:
        row = await DB.fetch_one(
            "SELECT id FROM tasks WHERE kind=? AND link=? ORDER BY id LIMIT 1", (kind, link)
        )
        if row:
            created[(kind, link)] = int(row["id"])
            continue
        chat_id = None
        if username:
            raw = await DB.get_setting(f"chat_id:{username}")
            chat_id = int(raw) if raw else None
        if kind in {"channel", "group"} and chat_id is None:
            print(f"skip {title}: нет chat_id:{username}")
            continue
        task_id = await DB.create_task(OWNER, kind, title, link, chat_id, price, qty)
        await DB.execute(
            "UPDATE tasks SET created_at=? WHERE id=?", (now - days_ago * DAY, task_id)
        )
        created[(kind, link)] = task_id
        print(f"task #{task_id}: {kind} {title} {price}x{qty}")
    return created


async def cleanup() -> None:
    raw = await DB.get_setting(MARKER)
    if not raw:
        print("маркер не найден — нечего откатывать")
        return
    seeded: dict[str, int] = json.loads(raw)
    for task_id, amount in seeded.items():
        await DB.execute(
            "UPDATE tasks SET done=MAX(done-?,0) WHERE id=?", (int(amount), int(task_id))
        )
    # только диапазон демо-id: у реальных пользователей id тоже может быть > DEMO_BASE
    rng = (DEMO_BASE, DEMO_LAST)
    removed = await DB.execute(
        "DELETE FROM submissions WHERE user_id BETWEEN ? AND ?", rng
    )
    await DB.execute("DELETE FROM grants WHERE user_id BETWEEN ? AND ?", rng)
    await DB.execute("DELETE FROM hidden_tasks WHERE user_id BETWEEN ? AND ?", rng)
    await DB.execute("DELETE FROM subscription_retention WHERE user_id BETWEEN ? AND ?", rng)
    users = await DB.execute("DELETE FROM users WHERE id BETWEEN ? AND ?", rng)
    await DB.execute("DELETE FROM settings WHERE key=?", (MARKER,))
    print(f"удалено выполнений: {removed}, демо-пользователей: {users}")


async def seed() -> None:
    raw_marker = await DB.get_setting(MARKER)
    seeded: dict[str, int] = json.loads(raw_marker) if raw_marker else {}
    if raw_marker:
        print("маркер найден — дозаливаю выполнения до целевых значений")

    rng = random.Random(42)
    now = int(time.time())

    rows = _demo_users(rng)
    for uid, username, first_name, full_name, balance, bonus, xp, ref_id, created in rows:
        await DB.execute(
            "INSERT OR IGNORE INTO users(id, username, first_name, balance, bonus_balance, xp, ref_id, created_at)"
            " VALUES(?,?,?,?,?,?,?,?)",
            (uid, username, first_name, balance, bonus, xp, ref_id, created),
        )
        await DB.execute(
            "INSERT OR IGNORE INTO grants(user_id, kind, amount, created_at) VALUES(?,?,?,?)",
            (uid, "start", 5_000, created),
        )
    print(f"демо-пользователей: {len(rows)}")

    tasks = await _create_tasks()
    # старое задание #11 (бот на 2 места) почти исчерпано — расширяем
    await DB.execute("UPDATE tasks SET qty=40 WHERE id=11 AND qty<40")
    # старый пост-таск 3 вёл на приватный инвайт — переводим на реальный пост
    old_post = await DB.get_task(3)
    if old_post and str(old_post["link"]).startswith("https://t.me/+"):
        await DB.execute(
            "UPDATE tasks SET link=?, title=? WHERE id=3",
            ("https://t.me/prtronpromo/3", "Пост: новости PR TRON"),
        )

    demo_ids = [row[0] for row in rows]
    for (kind, link), target in TARGETS.items():
        task_id = tasks.get((kind, link))
        if not task_id:
            continue
        await _seed_task(task_id, target, demo_ids, rng, now, seeded)
    for task_id, target in LEGACY_TARGETS.items():
        await _seed_task(task_id, target, demo_ids, rng, now, seeded)

    await DB.set_setting(MARKER, json.dumps(seeded))
    stats = await DB.stats()
    print(
        "итог: пользователей {users}, заданий {tasks}, выполнений {done} "
        "(каналы {channel_done}, группы {group_done}, посты {post_done}, "
        "реакции {reaction_done}, боты {bot_done}, бусты {boost_done})".format(**stats)
    )


async def _seed_task(
    task_id: int,
    target: int,
    demo_ids: list[int],
    rng: random.Random,
    now: int,
    seeded: dict[str, int],
) -> None:
    task = await DB.get_task(task_id)
    if not task:
        return
    current = int(task["done"])
    if current >= target:
        return
    need = min(target - current, len(demo_ids), int(task["qty"]) - current)
    if need <= 0:
        return
    start = max(int(task["created_at"]) + 60, now - 20 * DAY)
    if start > now - 3_600:
        start = now - 3_600
    picked = rng.sample(demo_ids, need)
    for user_id in picked:
        created = rng.randint(start, now - 900)
        decided = created + rng.randint(120, 7_200)
        await DB.execute(
            "INSERT OR IGNORE INTO submissions(task_id, user_id, status, reward, created_at, decided_at)"
            " VALUES(?,?,?,?,?,?)",
            (task_id, user_id, "confirmed", int(task["price"]), created, min(decided, now)),
        )
    await DB.execute("UPDATE tasks SET done=done+? WHERE id=?", (need, task_id))
    seeded[str(task_id)] = seeded.get(str(task_id), 0) + need
    print(f"task #{task_id} {task['kind']}: +{need} → {current + need}/{task['qty']}")


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cleanup", action="store_true", help="удалить демо-данные")
    args = parser.parse_args()
    await DB.init()
    if args.cleanup:
        await cleanup()
    else:
        await seed()


if __name__ == "__main__":
    asyncio.run(main())
