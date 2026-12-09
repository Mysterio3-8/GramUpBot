"""Конфигурация проекта GramUp.

Все значения читаются из .env (см. .env.example). Секреты в коде не хранятся.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
ASSETS_DIR = BASE_DIR / "assets"
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(exist_ok=True)


def _load_dotenv(path: Path) -> None:
    """Минимальный загрузчик .env без внешних зависимостей."""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


_load_dotenv(BASE_DIR / ".env")


def _ids(value: str) -> tuple[int, ...]:
    out: list[int] = []
    for chunk in value.replace(";", ",").split(","):
        chunk = chunk.strip()
        if chunk.lstrip("-").isdigit():
            out.append(int(chunk))
    return tuple(out)


@dataclass(frozen=True)
class Brand:
    name: str = os.getenv("BRAND_NAME", "GramUp")
    currency: str = os.getenv("BRAND_CURRENCY", "GRAM")
    currency_full: str = os.getenv("BRAND_CURRENCY_FULL", "GramUp")
    tagline: str = os.getenv("BRAND_TAGLINE", "Продвижение в Telegram без бюджета")
    support: str = os.getenv("BRAND_SUPPORT", "@GramUpSupport_bot")
    news: str = os.getenv("BRAND_NEWS", "@GramUpNews")
    manager: str = os.getenv("BRAND_MANAGER", "@GramUpManager")
    color_primary: str = os.getenv("BRAND_COLOR", "#22D3EE")


@dataclass(frozen=True)
class Config:
    token: str = os.getenv("BOT_TOKEN", "")
    username: str = os.getenv("BOT_USERNAME", "GramUpPromoBot")
    admin_ids: tuple[int, ...] = field(default_factory=lambda: _ids(os.getenv("ADMIN_IDS", "")))
    db_path: Path = DATA_DIR / "app.db"
    brand: Brand = field(default_factory=Brand)

    # Экономика
    stars_per_100k: int = int(os.getenv("STARS_PER_100K", "55"))  # сколько Stars за 100 000 GRAM
    gram_per_star: int = int(os.getenv("GRAM_PER_STAR", "1800"))  # курс пополнения: GRAM за 1 ⭐
    min_topup_stars: int = int(os.getenv("MIN_TOPUP_STARS", "50"))
    subscribe_hold_days: int = int(os.getenv("SUBSCRIBE_HOLD_DAYS", "7"))
    platform_fee_percent: float = float(os.getenv("PLATFORM_FEE_PERCENT", "20"))
    referral_topup_percent: float = float(os.getenv("REFERRAL_TOPUP_PERCENT", "10"))
    referral_task_percent: float = float(os.getenv("REFERRAL_TASK_PERCENT", "3"))
    task_page_size: int = 10

    @property
    def configured(self) -> bool:
        return bool(self.token)

    def to_rate(self, stars: int) -> int:
        """Сколько GRAM даёт N Stars (курс GRAM_PER_STAR)."""
        return int(stars * self.gram_per_star)


CONFIG = Config()
BRAND = CONFIG.brand
