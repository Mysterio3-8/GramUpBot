# MEMORY — клон Telegram-бота @pr_gramapp (PR TRON)

> Файл преемственности между ИИ-агентами. Обновлять после каждого значимого шага.
> Обновлено: 2026-12-09

## Проект

Клон **PR GRAM** (`@pr_gramapp`, 122 543 users) — платформа взаимного продвижения в Telegram.
Требование: **те же функции**, но **свой бренд**.

- Бренд: **PR TRON**, валюта **TRON**, слоган «Продвижение в Telegram без бюджета».
- Бот: **@PRTronBot**, id `9255706521`, токен в `.env` (`BOT_TOKEN`).
- Старый тестовый бот `@GramUpPromoBot` (id `9242616750`) больше не используется — можно удалить в BotFather.
- Стартовый бонус: **50 000 TRON** каждому (env `START_BONUS`, таблица `grants` делает начисление идемпотентным).
- Палитра: тёмно-зелёный + emerald `#10B981`; арт пользователя (два диалога).

Рабочая папка: `C:\Users\Илья\Desktop\PR`.
Карта оригинала: `docs/RESEARCH.md`. Бренд: `docs/BRAND.md`. Деплой: `docs/DEPLOY.md`.
Профиль бота: `docs/BOTFATHER.md`.

## Статус

| Этап | Статус |
|---|---|
| 1. Разведка бота | ✅ основное снято |
| 2. Брендинг PR TRON / TRON | ✅ код, `.env`, тексты, ассеты |
| 3. Картинки/видео | ✅ арт пользователя в `assets/brand/` (+ `cards/`, `stickers/`, `levelup.*`) |
| 4. Каркас | ✅ `app/` — config, db, texts, keyboards, services, handlers |
| 5. Модули | ✅ start / earn / advertise (авто-задания) / cabinet / checks (лимит) / forced_sub / support / admin |
| 6. Деплой | 🟡 новый токен нужно залить на сервер и перезапустить |
| 7. Оформление @PRTronBot | 🟡 имя/username есть; аватар, описание, команды — выставить |

## Что сделано

- Полный бот на **aiogram 3.34 + aiosqlite**: все экраны, 8 кнопок меню, 6 категорий,
  пакеты Stars, рефералка, 7 уровней, чеки, ОП, поддержка, админка.
- Чек-лимит уровня реально применяется: `checks_sum_today()` + `levels.check_limit`
  (`app/handlers/checks.py`), в меню показывается остаток на сутки.
- Авто-задания: `@router.channel_post()` создаёт задание `post` при новом посте в канале,
  где включён авто-режим. Настройка в «Рекламировать → Авто-задания», привязка по chat_id,
  цена/количество в `settings` (`auto_cfg:<chat_id>`), при нехватке баланса авто выключается.
- Пополнение: единый курс `TRON_PER_STAR=1800`, `CONFIG.to_rate()` / `CONFIG.to_stars()`.
- Стартовый бонус: при регистрации + разово всем существующим на старте (`DB.grant_to_all`).
- Карточки разделов отправляются как фото с подписью (`app/services/media.py`).
- Репозиторий GitHub запушен (**SHA-256**!): https://github.com/Mysterio3-8/GramUpBot

## Что осталось

1. Залить новый `.env` на сервер, `systemctl restart gramup-bot`, проверить логи.
2. Профиль @PRTronBot: `/setuserpic` (`assets/brand/logo.png`), `setMyDescription`,
   `setMyShortDescription`, `setMyCommands` (см. `docs/BOTFATHER.md`).
3. Уведомление о новом уровне с `levelup_card.png` / `levelup.mp4` (ассеты есть, код не подключён).
4. «Настоящие» данные: канал новостей @PRTronNews, пара реальных заданий в боте.
5. Удалить старый бот @GramUpPromoBot в BotFather (по желанию).

## Окружение

- Python 3.12.10 локально, 3.14.4 на сервере; aiogram 3.34, aiosqlite, Pillow, ffmpeg.
- PowerShell; кириллица в путях отображается как `����` — норма.
- Telegram Web залогинен в in-app браузере (вкладка `web.telegram.org/k`).
  Работает через локальный Xray-прокси `127.0.0.1:10811`; после работ вернуть системный
  прокси `ProxyEnable=0`, `ProxyServer=127.0.0.1:7897`.
- `agent-desktop` не использовать для рабочего стола — только in-app браузер.

## Правила работы с Telegram Web

```js
// нажать инлайн/reply кнопку по тексту
const b=[...document.querySelectorAll('.reply-markup-button')].reverse()
        .find(x=>x.innerText.includes('Назад'));
b.click();
// прочитать последнее сообщение
const bs=[...document.querySelectorAll('.bubble:not(.service)')];
bs[bs.length-1].innerText
```

Отправка текста: `browser.fill` в `[textbox] "Message"` + `browser.press` Enter (иногда дважды —
первый Enter выбирает команду из подсказок). `t.me/<bot>` редиректит на `tg://`.

## Важные грабли

- Репозиторий SHA-256: обычный `git init` ломает push.
- `.env` на сервер только через base64 UTF-8, иначе кириллица бьётся.
- Один поллер на токен: локальный `python -m app.main` останавливать перед серверным.
- Bot API: кириллица только байтами UTF-8 с `Content-Type: application/json; charset=utf-8`.
