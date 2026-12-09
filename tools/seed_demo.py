"""Разовое наполнение бота реальными данными (запускать на сервере).

Идемпотентно: повторный запуск не создаёт дубликаты.
"""
from __future__ import annotations

import asyncio

from app.config import BRAND
from app.db import DB

OWNER = 5852263277
NEWS_INVITE = "https://t.me/+_NtsWwPHQaIzYzEy"

DEMO_TASKS = [
    ("bot", "PR TRON — основной бот", "https://t.me/PRTronBot", 5_000, 50),
    ("bot", "PR TRON HELP — поддержка", "https://t.me/PRTronHelpBot", 3_000, 40),
    ("post", "Новости PR TRON", NEWS_INVITE, 2_000, 100),
]


async def main() -> None:
    await DB.init()
    await DB.add_balance(OWNER, 1_000_000)

    existing = await DB.owner_tasks(OWNER)
    have = {(t["kind"], t["link"]) for t in existing}
    created = []
    for kind, title, link, price, qty in DEMO_TASKS:
        if (kind, link) in have:
            continue
        task_id = await DB.create_task(OWNER, kind, title, link, None, price, qty)
        created.append((task_id, title))

    me = await DB.get_user(OWNER)
    print(f"owner balance: {int(me['balance'])} {BRAND.currency}")
    print("created:", created or "nothing new")
    print("owner tasks:", len(await DB.owner_tasks(OWNER)))


asyncio.run(main())
