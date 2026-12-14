"""Оформление публичных каналов/группы PR TRON и публикация постов.

Запускать на сервере: `.venv/bin/python -m tools.setup_channels`.
Идемпотентность: посты создаются один раз, их id сохраняются в settings;
повторный запуск не публикует дубликаты, а только обновляет оформление.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

from aiogram import Bot
from aiogram.types import FSInputFile

from app.config import ASSETS_DIR, CONFIG
from app.db import DB

PROMO = "prtronpromo"
EARN = "prtron_earn"
CHAT = "prtron_chat"

DESCRIPTIONS = {
    PROMO: "Продвижение в Telegram без бюджета: задания, подписки и бонусы PR TRON. Официальный канал платформы.",
    EARN: "Проверенные способы заработка: задания, подписки, боты и вывод TRON. Новые задания каждый день.",
    CHAT: "Общение участников PR TRON: задания, вывод, помощь новичкам. Правила — в закрепе.",
}

AVATARS = {
    PROMO: ASSETS_DIR / "brand" / "logo.png",
    EARN: ASSETS_DIR / "brand" / "cards" / "02_earn.png",
    CHAT: ASSETS_DIR / "brand" / "logo.png",
}

PROMO_POST = (
    "🚀 <b>PR TRON — продвижение в Telegram без бюджета</b>\n\n"
    "Выполняй задания: подписки, просмотры, реакции, бусты и запуски ботов — "
    "и получай TRON прямо на баланс.\n\n"
    "• Бонус новичкам — 5 000 TRON\n"
    "• Вывод от 1 000 TRON\n"
    "• Новые задания каждый день\n\n"
    "👇 Заходи в бота: @PRTronBot"
)

EARN_POST = (
    "💸 <b>Как заработать первые TRON</b>\n\n"
    "1. Открой @PRTronBot и нажми «Заработать»\n"
    "2. Выбери задание: подписка от 1 200 TRON, просмотр поста от 300 TRON\n"
    "3. Выполни и получи награду на баланс\n"
    "4. Выведи TRON на кошелёк\n\n"
    "Подписки проверяются автоматически, награда приходит сразу. "
    "Не отписывайся 7 дней — иначе выплата отменится."
)

CHAT_POST = (
    "👋 <b>Добро пожаловать в чат PR TRON</b>\n\n"
    "Здесь обсуждаем задания, вывод и продвижение в Telegram. "
    "Помогаем новичкам и делимся рабочими связками.\n\n"
    "🤖 Бот платформы: @PRTronBot\n"
    "🆘 Поддержка: @PRTronHelpBot"
)


async def _ensure_post(bot: Bot, chat_id: int, key: str, text: str, photo: Path | None) -> int:
    saved = await DB.get_setting(key)
    if saved:
        return int(saved)
    msg = await bot.send_photo(
        chat_id, FSInputFile(photo), caption=text, parse_mode="HTML"
    ) if photo else await bot.send_message(chat_id, text, parse_mode="HTML")
    await DB.set_setting(key, str(msg.message_id))
    return msg.message_id


async def main() -> None:
    await DB.init()
    if not CONFIG.token:
        raise SystemExit("BOT_TOKEN не задан")
    bot = Bot(CONFIG.token)
    report: dict[str, dict] = {}
    try:
        me = await bot.get_me()
        print(f"bot: @{me.username} ({me.id})")
        chats: dict[str, int] = {}
        for username in (PROMO, EARN, CHAT):
            chat = await bot.get_chat(f"@{username}")
            chats[username] = chat.id
            await DB.set_setting(f"chat_id:{username}", str(chat.id))
            member = await bot.get_chat_member(chat.id, me.id)
            info = {"id": chat.id, "title": chat.title, "type": chat.type, "bot": member.status}
            try:
                await bot.set_chat_photo(chat.id, photo=FSInputFile(AVATARS[username]))
                info["avatar"] = "ok"
            except Exception as exc:  # noqa: BLE001
                info["avatar"] = f"error: {exc}"
            try:
                await bot.set_chat_description(chat.id, description=DESCRIPTIONS[username])
                info["description"] = "ok"
            except Exception as exc:  # noqa: BLE001
                info["description"] = f"error: {exc}"
            report[username] = info
            print(username, info)

        promo_id = await _ensure_post(
            bot, chats[PROMO], "channel_post:prtronpromo", PROMO_POST,
            ASSETS_DIR / "brand" / "promo_post.png",
        )
        earn_id = await _ensure_post(
            bot, chats[EARN], "channel_post:prtron_earn", EARN_POST, None,
        )
        chat_id_post = await _ensure_post(
            bot, chats[CHAT], "channel_post:prtron_chat", CHAT_POST, None,
        )
        try:
            await bot.pin_chat_message(chats[PROMO], promo_id, disable_notification=True)
        except Exception as exc:  # noqa: BLE001
            print("pin promo:", exc)
        try:
            await bot.pin_chat_message(chats[CHAT], chat_id_post, disable_notification=True)
        except Exception as exc:  # noqa: BLE001
            print("pin chat:", exc)
        report["posts"] = {
            "prtronpromo": promo_id,
            "prtron_earn": earn_id,
            "prtron_chat": chat_id_post,
        }
        Path("data/channels.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(json.dumps(report, ensure_ascii=False, indent=2))
    finally:
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
