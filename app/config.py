"""Конфигурация проекта PR TRON.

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
    name: str = os.getenv("BRAND_NAME", "PR TRON")
    currency: str = os.getenv("BRAND_CURRENCY", "TRON")
    currency_full: str = os.getenv("BRAND_CURRENCY_FULL", "PR TRON")
    tagline: str = os.getenv("BRAND_TAGLINE", "Продвижение в Telegram без бюджета")
    support: str = os.getenv("BRAND_SUPPORT", "@PRTronHelpBot")
    news: str = os.getenv("BRAND_NEWS", "@PRTronNews")
    news_link: str = os.getenv("BRAND_NEWS_LINK", "https://t.me/+_NtsWwPHQaIzYzEy")
    privacy_link: str = os.getenv(
        "BRAND_PRIVACY_LINK",
        "https://telegra.ph/Politika-konfidencialnosti-PR-TRON-12-10",
    )
    instruction_link: str = os.getenv(
        "BRAND_INSTRUCTION_LINK",
        "https://telegra.ph/Instrukciya-po-ispolzovaniyu-PR-TRON-12-12",
    )
    vk_link: str = os.getenv("BRAND_VK_LINK", "")
    manager: str = os.getenv("BRAND_MANAGER", "@PRTronHelpBot")
    color_primary: str = os.getenv("BRAND_COLOR", "#10B981")


@dataclass(frozen=True)
class Config:
    token: str = os.getenv("BOT_TOKEN", "")
    username: str = os.getenv("BOT_USERNAME", "PRTronBot")
    help_token: str = os.getenv("HELP_BOT_TOKEN", "")
    help_username: str = os.getenv("HELP_BOT_USERNAME", "PRTronHelpBot")
    verify_webapp_url: str = os.getenv(
        "VERIFY_WEBAPP_URL",
        (os.getenv("WEB_PUBLIC_URL") or "https://admin-prtron.94.228.169.126.nip.io").rstrip("/") + "/verify",
    )
    admin_ids: tuple[int, ...] = field(default_factory=lambda: _ids(os.getenv("ADMIN_IDS", "")))
    db_path: Path = DATA_DIR / "app.db"
    brand: Brand = field(default_factory=Brand)

    # Экономика
    tron_per_star: int = int(os.getenv("TRON_PER_STAR", os.getenv("GRAM_PER_STAR", "1800")))
    start_bonus: int = int(os.getenv("START_BONUS", "5000"))  # стартовый баланс новичка
    min_topup_stars: int = int(os.getenv("MIN_TOPUP_STARS", "50"))
    subscribe_hold_days: int = int(os.getenv("SUBSCRIBE_HOLD_DAYS", "7"))
    platform_fee_percent: float = float(os.getenv("PLATFORM_FEE_PERCENT", "20"))
    referral_topup_percent: float = float(os.getenv("REFERRAL_TOPUP_PERCENT", "10"))
    referral_task_percent: float = float(os.getenv("REFERRAL_TASK_PERCENT", "3"))
    # Бонус за друга. Как в оригинале — 35 000. Начисляется после первого
    # пополнения приглашённого, поэтому ферма на стартовых аккаунтах не работает.
    referral_bonus: int = int(os.getenv("REFERRAL_BONUS", "35000"))
    task_page_size: int = 10

    @property
    def configured(self) -> bool:
        return bool(self.token)

    def to_rate(self, stars: int) -> int:
        """Сколько TRON даёт N Stars (курс TRON_PER_STAR)."""
        return int(stars * self.tron_per_star)

    def to_stars(self, amount: int) -> int:
        """Сколько Stars нужно за N TRON (округление вверх, не ниже минимума)."""
        stars = -(-int(amount) // max(self.tron_per_star, 1))
        return max(self.min_topup_stars, stars)

    def pack_amount(self, stars: int) -> int:
        """Сумма пакета: как в оригинале, с округлением вверх до 10 000."""
        amount = self.to_rate(stars)
        return -(-amount // 10_000) * 10_000


CONFIG = Config()
BRAND = CONFIG.brand
