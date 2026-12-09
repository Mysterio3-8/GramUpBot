# Регистрация бота и оформление профиля

## 1. Данные бота

| Параметр | Значение |
|---|---|
| Имя (отображаемое) | **PR TRON** |
| Username | **@PRTronBot** |
| Bot ID | `9255706521` |
| Токен | в `.env` → `BOT_TOKEN` (не хранить в репозитории) |
| Аватар | `assets/brand/logo.png` (1024×1024, BotFather `/setuserpic`) |

Старый тестовый бот `@GramUpPromoBot` (id `9242616750`) больше не используется.

## 2. Описание (About / Description)

About (короткое, до 120 символов):

```
PR TRON — взаимный пиар в Telegram. Зарабатывайте TRON за подписки, просмотры и реакции.
```

Description (до 512 символов):

```
🌿 PR TRON — платформа взаимного продвижения в Telegram.

• Зарабатывайте TRON, выполняя простые задания: подписки, просмотры, реакции, боты, бусты
• Рекламируйте свои каналы и группы — платите только за реальных подписчиков
• Создавайте чеки и делитесь TRON с подписчиками
• Пополнение через Telegram Stars, зачисление мгновенное

Стартовый бонус: 50 000 TRON.
Поддержка: кнопка «Поддержка» в боте или команда /support
```

Команды:

```
start - Главное меню
menu - Вернуться в меню
support - Написать в поддержку
```

## 3. Аватар

`assets/brand/logo.png` (пользовательский арт: два белых диалога на зелёном фоне).
Загружается через BotFather `/setuserpic` или Bot API `setMyPhoto` (если доступно).

## 4. Приветственная анимация

`assets/brand/welcome.mp4` (6 с, 1080×1080) — отправляется кодом в `send_welcome`
при `/start`. Отдельная настройка в BotFather не нужна.

## 5. Оформление через Bot API

Профиль выставляется без BotFather:

```powershell
$t = "<BOT_TOKEN>"
$h = @{ "Content-Type" = "application/json; charset=utf-8" }
Invoke-RestMethod -Method Post -Uri "https://api.telegram.org/bot$t/setMyName" -Headers $h -Body ([Text.Encoding]::UTF8.GetBytes('{"name":"PR TRON"}'))
Invoke-RestMethod -Method Post -Uri "https://api.telegram.org/bot$t/setMyDescription" -Headers $h -Body ([Text.Encoding]::UTF8.GetBytes('{"description":"..."}'))
Invoke-RestMethod -Method Post -Uri "https://api.telegram.org/bot$t/setMyShortDescription" -Headers $h -Body ([Text.Encoding]::UTF8.GetBytes('{"short_description":"..."}'))
Invoke-RestMethod -Method Post -Uri "https://api.telegram.org/bot$t/setMyCommands" -Headers $h -Body ([Text.Encoding]::UTF8.GetBytes('{"commands":[{"command":"start","description":"Главное меню"}]}'))
```

Кириллица ломается, если отправлять строку без `charset=utf-8` — всегда шлите байтами UTF-8.

Аватар ставится методом `setMyProfilePhoto` (multipart, JPG):

```powershell
$t = "<BOT_TOKEN>"
curl.exe -s -X POST "https://api.telegram.org/bot$t/setMyProfilePhoto" `
  -F "photo=<photo.json;type=application/json" `
  -F "avatar=@avatar.jpg;type=image/jpeg"
```

`photo.json` = `{"type":"static","photo":"attach://avatar"}`. Так оформлен `@PRTronHelpBot`.

## 6. Бот поддержки

| Параметр | Значение |
|---|---|
| Имя | **PR TRON HELP** |
| Username | **@PRTronHelpBot** |
| Bot ID | `9299494919` |
| Токен | `.env` → `HELP_BOT_TOKEN` |
| Процесс | systemd `prtron-help.service` (`python -m app.help_bot`) |
| Аватар | выставлен через Bot API `setMyProfilePhoto` (`assets/brand/logo.png` → JPG 1024×1024) |

Логика: пользователь пишет обращение → оно уходит всем `ADMIN_IDS`; админ отвечает
**реплаем** на это сообщение → ответ возвращается пользователю. Соответствие
«сообщение админа → пользователь» хранится в таблице `support_msgs`.

## 7. Канал новостей

| Параметр | Значение |
|---|---|
| Название | PR TRON \| Новости |
| Тип | приватный канал (публичный юзернейм не выставлен) |
| Инвайт | `https://t.me/+_NtsWwPHQaIzYzEy` |
| Настройка в боте | `BRAND_NEWS_LINK` в `.env` |

## 8. Продакшн

- Добавьте бота в администраторы рекламируемых каналов — иначе проверка подписки не работает.
- Для авто-заданий бот должен быть администратором канала с правом публикации.
- Для ОП добавьте бота в группу администратором.
