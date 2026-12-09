# MEMORY — клон Telegram-бота @pr_gramapp

> Файл преемственности между ИИ-агентами. Обновлять после каждого значимого шага.
> Обновлено: 2026-12-09

## Проект

Клон **PR GRAM** (`@pr_gramapp`, 122 543 users) — платформа взаимного продвижения в Telegram.
Требование: **те же функции**, но **свой бренд**. Название выбрано: **GramUp**,
валюта **GRAM**, юзернейм-заготовка `@GramUpPromoBot`, слоган «Продвижение в Telegram без бюджета».

Рабочая папка: `C:\Users\Илья\Desktop\PR`.
Карта оригинала: `docs/RESEARCH.md`. Описание проекта: `README.md`.

## Статус

| Этап | Статус |
|---|---|
| 1. Разведка бота | ✅ основное снято (главное меню, заработать, рекламировать, кабинет, уровни, пополнение, чеки, ОП) |
| 2. Брендинг | ✅ GramUp / GRAM / палитра navy-cyan-violet |
| 3. Картинки/видео | ✅ генерируются `tools/make_assets.py` (PIL+ffmpeg): logo.png, banner.png, welcome.mp4, welcome.gif |
| 4. Каркас | ✅ `app/` — config, db, texts, keyboards, services, handlers |
| 5. Модули | ✅ start / earn / advertise / cabinet / checks / forced_sub / admin |
| 6. Тесты и деплой | 🟡 синтаксис OK, нужен живой запуск с токеном |
| 7. Регистрация бота в @BotFather | ⬜ нужен токен от пользователя |

## Что уже сделано

- Снята структура оригинала через Telegram Web (см. `docs/RESEARCH.md`): 8 кнопок главного меню,
  6 категорий заработка, меню рекламы с 6 типами, кабинет, 7 уровней, пакеты пополнения Stars,
  чеки с верификацией, ОП.
- Написан бот на **aiogram 3.34 + aiosqlite**:
  - `app/config.py` — бренд/экономика через `.env`;
  - `app/db.py` — пользователи, задания, выполнения, чеки, пополнения, force-sub;
  - `app/texts.py` — все русские тексты;
  - `app/keyboards.py` — reply-меню + inline;
  - `app/services/levels.py` — 7 уровней (Старт…Пульсар);
  - `app/services/tasks.py` — проверка подписки, начисления, реферальные проценты;
  - `app/handlers/*` — все разделы.
- Генератор ассетов `tools/make_assets.py` (без внешних API — баланс OpenCode API пуст,
  `generate_image` недоступен).

## Что осталось

1. **Токен и юзернейм.** Пользователь должен создать бота в @BotFather (или дать существующий токен),
   вписать `BOT_TOKEN`, `BOT_USERNAME`, `ADMIN_IDS` в `.env`.
2. Прогнать живой смоук: `/start`, меню, создание задания, оплата Stars (тестовый платёж).
3. Загрузить в BotFather: аватар `assets/brand/logo.png`, описание, `welcome.mp4` в приветствие
   (описание — `docs/BOTFATHER.md`).
4. Дошлифовать: точные цены/комиссии, лимиты чеков за сутки (сейчас лимит проверяется по сумме,
   нет учёта суммы за 24 ч), автозадания (сейчас заглушка с переключателем).
5. Тесты: pytest на уровни/чеки/начисления.

## Окружение

- Python 3.12.10, aiogram 3.34.0, aiosqlite 0.22.1, Pillow есть, ffmpeg 9.0.2 (gyan.dev) в PATH.
- PowerShell; кириллица в путях (`C:\Users\Илья\...`) — в консоли отображается как `����`, это норма.
- Telegram Web залогинен в in-app браузере OpenCode (вкладка `web.telegram.org/k`).
- `agent-desktop` на этой машине частично сломан: починен ACL (`icacls ... /remove:g HOME-PC\CodexSandboxUsers`),
  но `desktop_snapshot` для OpenCode.exe уходит в таймаут, Chrome — APP_NOT_FOUND.
  Для работы с Telegram Web надёжнее `tools.browser.*` + JS-клики по `.reply-markup-button`.

## Правила работы с Telegram Web (если продолжать разведку)

```js
// нажать инлайн/reply кнопку по тексту
const b=[...document.querySelectorAll('.reply-markup-button')].reverse()
        .find(x=>x.innerText.includes('Назад'));
b.click();
// прочитать последнее сообщение
const bs=[...document.querySelectorAll('.bubble:not(.service)')];
bs[bs.length-1].innerText
```
Отправка текста: `browser.fill` в `[textbox] "Message"` + `browser.press` Enter.
`/start` перезапускает меню. `t.me/<bot>` в браузере редиректит на `tg://` и падает с ERR_ABORTED.

## Открытые вопросы

- Точный юзернейм бота (свободен ли `GramUpPromoBot`).
- Нужны ли реальные выплаты и приём платежей помимо Stars.
- Куда деплоить (VPS/локально) и нужен ли вебхук.
