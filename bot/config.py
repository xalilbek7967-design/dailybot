from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from datetime import timedelta, timezone, tzinfo
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv

load_dotenv()

INCOME_CATEGORIES: list[str] = [
    "💼 Oylik maosh",
    "💻 Qo'shimcha daromad",
    "📈 Biznes / Savdo",
    "🎁 Bonus / Sovg'a",
    "🤝 Qarz oldim",
    "🔄 Qarz qaytishi",
    "🏦 Kredit oldim",
    "📋 Menga qarzdor",
    "➕ Boshqa kirim",
]

EXPENSE_CATEGORIES: list[str] = [
    "🍔 Ovqat / Oziq-ovqat",
    "🚕 Transport / Yo'lkira",
    "🏠 Uy-joy / Kommunal",
    "🛒 Xaridlar / Kiyim",
    "💊 Sog'liq / Dori",
    "📱 Aloqa / Internet",
    "🎓 Ta'lim / Kurslar",
    "🤝 Qarz berdim",
    "🔄 Qarzimni qaytardim",
    "🏦 Kredit to'lovi",
    "📋 Mening qarzim",
    "🎉 Dam olish / Boshqa",
    "📌 Boshqa chiqim",
]


# "Kreditim bor", "Sardorga 2 mln berishim kerak", "Jasur menga 500 ming berishi kerak":
# a debt that already exists, not money moving today. It goes to the debts list only
# and never changes income, expense or balance.
NON_CASH_CATEGORIES: tuple[str, ...] = ("📋 Mening qarzim", "📋 Menga qarzdor")


def resolve_timezone(tz_name: str) -> tzinfo:
    """Resolve an IANA timezone name with a safe UTC+5 fallback for Tashkent."""
    try:
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        if tz_name == "Asia/Tashkent":
            return timezone(timedelta(hours=5), name="Asia/Tashkent")
        return timezone.utc


@dataclass(frozen=True)
class Config:
    bot_token: str
    db_path: Path
    timezone_name: str
    tz: tzinfo
    openai_api_key: str | None
    gemini_api_key: str | None = None
    port: int | None = None
    webhook_url: str | None = None
    webhook_secret: str | None = None
    database_url: str | None = None
    db_schema: str = "moliya"
    admin_ids: frozenset[int] = frozenset()
    # Mandatory channel subscription check (load_config turns it on with @aqrablochin)
    required_channel: str | None = None
    required_channel_url: str = "https://t.me/aqrablochin"
    # Ask name + surname and phone before the bot can be used (REQUIRE_REGISTRATION=0 turns it off)
    require_registration: bool = False
    # Channel for "new user" notifications; if empty it is taken from the database
    # (set automatically when an admin adds the bot to a channel as administrator)
    log_channel_id: int | None = None
    # Performance & diagnostics (all optional, safe defaults)
    log_timing: bool = False
    slow_log_ms: int = 500
    gemini_timeout_s: float = 12.0
    gemini_total_timeout_s: float = 25.0

    def is_admin(self, user_id: int | None) -> bool:
        return user_id is not None and user_id in self.admin_ids


def parse_admin_ids(raw: str) -> frozenset[int]:
    """'123, 456' -> {123, 456}; anything that is not a number is ignored."""
    return frozenset(int(p) for p in raw.replace(";", ",").split(",") if p.strip().isdigit())


def _parse_bool(raw: str) -> bool:
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _parse_positive_int(raw: str, default: int) -> int:
    raw = raw.strip()
    return int(raw) if raw.isdigit() and int(raw) > 0 else default


def _parse_positive_float(raw: str, default: float) -> float:
    raw = raw.strip()
    if not raw:
        return default
    try:
        val = float(raw)
        return val if val > 0 else default
    except ValueError:
        return default


def load_config() -> Config:
    """Load configuration from environment variables."""
    tz_name = os.getenv("TIMEZONE", "Asia/Tashkent").strip() or "Asia/Tashkent"
    db_path = Path(os.getenv("DB_PATH", "data/bot.db").strip() or "data/bot.db")
    openai_key = os.getenv("OPENAI_API_KEY", "").strip() or None
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip() or None
    port_raw = os.getenv("PORT", "").strip()
    port = int(port_raw) if port_raw.isdigit() else None
    webhook_url = (
        os.getenv("WEBHOOK_URL", "").strip()
        or os.getenv("RENDER_EXTERNAL_URL", "").strip()
        or None
    )
    bot_token = os.getenv("BOT_TOKEN", "").strip()
    webhook_secret = os.getenv("WEBHOOK_SECRET", "").strip() or None
    if webhook_url and not webhook_secret and bot_token:
        # Without a secret anyone could POST fake updates to /webhook; derive a stable one from the token
        webhook_secret = hashlib.sha256(bot_token.encode()).hexdigest()[:48]
    req_chan_raw = os.getenv("REQUIRED_CHANNEL", "@aqrablochin").strip()
    req_channel = req_chan_raw if req_chan_raw and req_chan_raw.lower() != "none" else None
    req_url_raw = os.getenv("REQUIRED_CHANNEL_URL", "").strip()
    if req_url_raw:
        req_url = req_url_raw
    elif req_channel:
        clean_name = req_channel.lstrip("@")
        req_url = f"https://t.me/{clean_name}"
    else:
        req_url = "https://t.me/aqrablochin"

    return Config(
        bot_token=bot_token,
        db_path=db_path,
        timezone_name=tz_name,
        tz=resolve_timezone(tz_name),
        openai_api_key=openai_key,
        gemini_api_key=gemini_key,
        port=port,
        webhook_url=webhook_url,
        webhook_secret=webhook_secret,
        database_url=os.getenv("DATABASE_URL", "").strip() or None,
        db_schema=os.getenv("DB_SCHEMA", "moliya").strip() or "moliya",
        admin_ids=parse_admin_ids(os.getenv("ADMIN_IDS", "")),
        required_channel=req_channel,
        required_channel_url=req_url,
        require_registration=_parse_bool(os.getenv("REQUIRE_REGISTRATION", "1")),
        log_channel_id=_parse_chat_id(os.getenv("LOG_CHANNEL_ID", "")),
        log_timing=_parse_bool(os.getenv("LOG_TIMING", "")),
        slow_log_ms=_parse_positive_int(os.getenv("SLOW_LOG_MS", ""), 500),
        gemini_timeout_s=_parse_positive_float(os.getenv("GEMINI_TIMEOUT_S", ""), 12.0),
        gemini_total_timeout_s=_parse_positive_float(os.getenv("GEMINI_TOTAL_TIMEOUT_S", ""), 25.0),
    )


def _parse_chat_id(raw: str) -> int | None:
    raw = raw.strip()
    return int(raw) if raw.lstrip("-").isdigit() else None
