# Деплой PR TRON

## Перед установкой или обновлением systemd

Подготовь аккаунт `prtron` без shell и sudo. Код и виртуальное окружение
не должны быть доступны на запись этому аккаунту; `.env` должен быть
обычным файлом `root:prtron`, режим `0640`. Только каталог `data/` должен
быть доступен сервису на запись. Если бот уже работает, сначала проверь
консоль и сохрани действующие units и согласованный бэкап SQLite. Не
меняй владельца базы, WAL или SHM при запущенных писателях. После остановки
обоих ботов проверь доступ к базе от `prtron` и выкатывай по одному сервису.
Не запускай pip от root. Шаблоны: `deploy/gramup-bot.service`,
`deploy/prtron-help.service`.

## Где живёт бот

| Что | Значение |
| --- | --- |
| Бот | [@PRTronBot](https://t.me/PRTronBot) (id `9255706521`) |
| Сервер | `<ssh-admin>@<VPS_HOST>` (Ubuntu, 2 ГБ RAM) |
| Каталог | `/opt/gramup-bot` |
| systemd | `gramup-bot.service` (автозапуск, `Restart=always`) |
| База | `/opt/gramup-bot/data/app.db` (SQLite, создаётся сама) |
| Логи | `journalctl -u gramup-bot -f` |
| Git | https://github.com/Mysterio3-8/PRTronBot (ветка `main`; старое имя GramUpBot перенаправляет) |

## Важно: репозиторий SHA-256

Репозиторий на GitHub создан в формате объектов **SHA-256** (не SHA-1).
Обычный `git init` даёт SHA-1, и `git push` падает с

```
fatal: the receiving end does not support this repository's hash algorithm
```

Поэтому локально репозиторий инициализирован так:

```powershell
git init --object-format=sha256
```

Не пересоздавайте `.git` обычным `git init` — push перестанет работать.

## Обновление кода

```powershell
cd C:\Users\Илья\Desktop\PR
git add -A; git commit -m "..." ; git push
ssh <ssh-admin>@<VPS_HOST> "cd /opt/gramup-bot && git pull -q origin main && systemctl restart gramup-bot"
```

Если менялся `.env` (локальный) — залить его отдельно, он не в git:

```powershell
$b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes((Get-Content .env -Raw -Encoding UTF8)))
ssh <ssh-admin>@<VPS_HOST> "cd /opt/gramup-bot && echo '$b64' | base64 -d > .env && chmod 600 .env && systemctl restart gramup-bot"
```

`-Encoding UTF8` обязателен: иначе кириллица в `.env` приедет мусором
(`РџСЂРѕРґРІРёР¶РµРЅРёРµ…`).

## Выкладка ветки `brand/emerald-coin` без слияния в `main`

Запускайте команды **в уже открытой SSH-сессии на сервере PR TRON**.
Ветка обновляет только фирменные файлы и документацию. Команды не трогают
`.env`, SQLite или локальную ветку `main`. Они останавливаются, если есть
незакоммиченные правки или обнаружены изменения за пределами ассетов и документации.

```bash
(
  set -e
  cd /opt/gramup-bot
  systemctl is-active --quiet gramup-bot.service
  if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
    echo "Есть локальные изменения, выкладка остановлена." >&2
    exit 1
  fi
  previous=$(git rev-parse HEAD)
  git fetch --no-tags origin refs/heads/brand/emerald-coin
  target=$(git rev-parse FETCH_HEAD)
  git merge-base --is-ancestor "$previous" "$target"
  if git diff --name-only "$previous" "$target" |
    grep -Ev '^(assets/brand/|docs/|README\.md$|tools/make_assets\.py$)' |
    grep -q .; then
    echo "В диапазоне есть изменения кода; сверить версии перед выкладкой." >&2
    exit 1
  fi
  printf 'Для отката сохраните SHA: %s\n' "$previous"
  git switch --detach "$target"
  git rev-parse HEAD
  systemctl is-active gramup-bot.service
)
```

Перезапуск для этой ветки не нужен: бот читает карточки и клипы с диска при
каждой отправке. После переключения открыть @PRTronBot, отправить `/start` и
нажать «Заработать», чтобы увидеть новую монету в обоих местах. Аватар
меняется отдельно, см. [BOTFATHER.md](BOTFATHER.md). Для отката при чистом
дереве: `git switch --detach <сохранённый SHA>`.

**Статус (2026-12-10, Dot):** ассеты проверены локально, все 8 тестов прошли;
выкладка не подтверждена. Прямой SSH из облака недоступен, автоматического
деплоя в GitHub нет.

## Проверка

```bash
ssh <ssh-admin>@<VPS_HOST> "systemctl status gramup-bot --no-pager | head -8"
ssh <ssh-admin>@<VPS_HOST> "journalctl -u gramup-bot -n 40 --no-pager"
```

В логе должно быть:

```
PR TRON: Запущен @PRTronBot (PR TRON) · валюта TRON
aiogram.dispatcher: Run polling for bot @PRTronBot id=9255706521
```

## Первая установка (с нуля)

```bash
cd /opt
git clone https://github.com/Mysterio3-8/PRTronBot.git gramup-bot
cd gramup-bot
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
nano .env                      # BOT_TOKEN, BOT_USERNAME, ADMIN_IDS, бренд
```

`/etc/systemd/system/gramup-bot.service`:

```ini
[Unit]
Description=PR TRON promo bot (@PRTronBot)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=prtron
Group=prtron
UMask=0077
NoNewPrivileges=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectSystem=strict
ProtectHome=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictSUIDSGID=yes
CapabilityBoundingSet=
AmbientCapabilities=
ReadWritePaths=/opt/gramup-bot/data
Environment=PYTHONDONTWRITEBYTECODE=1
WorkingDirectory=/opt/gramup-bot
ExecStart=/opt/gramup-bot/.venv/bin/python -m app.main
Restart=always
RestartSec=5
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
```

```bash
systemctl daemon-reload && systemctl enable --now gramup-bot
```

Бот поддержки `@PRTronHelpBot` живёт отдельным процессом из того же кода:

```ini
# /etc/systemd/system/prtron-help.service
[Unit]
Description=PR TRON help bot (@PRTronHelpBot)
After=network.target

[Service]
Type=simple
User=prtron
Group=prtron
UMask=0077
NoNewPrivileges=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectSystem=strict
ProtectHome=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictSUIDSGID=yes
CapabilityBoundingSet=
AmbientCapabilities=
ReadWritePaths=/opt/gramup-bot/data
Environment=PYTHONDONTWRITEBYTECODE=1
WorkingDirectory=/opt/gramup-bot
Environment=PYTHONUNBUFFERED=1
ExecStart=/opt/gramup-bot/.venv/bin/python -m app.help_bot
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

```bash
systemctl daemon-reload && systemctl enable --now prtron-help
```

В `.env` для него нужен `HELP_BOT_TOKEN` и `HELP_BOT_USERNAME=PRTronHelpBot`.

## Наполнение данными

```bash
ssh <ssh-admin>@<VPS_HOST> "cd /opt/gramup-bot && .venv/bin/python -m tools.seed_demo"
```

Скрипт идемпотентный: выдаёт владельцу 1 000 000 TRON и создаёт три реальных задания
(основной бот, бот поддержки, пост в канале новостей).

## Бэкап базы

```bash
ssh <ssh-admin>@<VPS_HOST> "tar -czf /root/gramup-$(date +%F).tar.gz -C /opt/gramup-bot data"
```

## Подводные камни

- Планета блокирует Telegram местами: `api.telegram.org` с сервера доступен,
  на локальной машине — через локальный прокси (xray/`TgWsProxy`).
- Один токен = один поллер. Локальный запуск при живом сервисе даёт
  `409 Conflict` в логах, поэтому локально бот держится только для отладки
  и останавливается.
- `assets/` (лого, баннер, `welcome.mp4`) лежат в git — после `git pull`
  на сервере новые картинки уже там, перезапуск не нужен для статики,
  но нужен для текстов.
