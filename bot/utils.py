from __future__ import annotations

import asyncio
import re
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, tzinfo
from typing import Any, AsyncIterator

from bot.i18n import DEFAULT_LANG, t, to_old_latin

_UNIT_MULTIPLIERS: dict[str, float] = {
    "mlrd": 1_000_000_000,
    "milliard": 1_000_000_000,
    "milliarda": 1_000_000_000,
    "milliardov": 1_000_000_000,
    "b": 1_000_000_000,
    "mln": 1_000_000,
    "million": 1_000_000,
    "milliona": 1_000_000,
    "millionov": 1_000_000,
    "m": 1_000_000,
    "ming": 1_000,
    "tis": 1_000,
    "tisyach": 1_000,
    "tisyachi": 1_000,
    "tisyacha": 1_000,
    "tisyachu": 1_000,
    "k": 1_000,
}

_CYR_UNIT_MAP = str.maketrans({
    "а": "a", "б": "b", "в": "v", "г": "g", "ғ": "g'", "д": "d",
    "е": "e", "ё": "yo", "ж": "j", "з": "z", "и": "i", "й": "y",
    "к": "k", "қ": "q", "л": "l", "м": "m", "н": "n", "о": "o",
    "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ў": "o'",
    "ф": "f", "х": "x", "ҳ": "h", "ц": "ts", "ч": "ch", "ш": "sh",
    "щ": "sh", "ъ": "'", "ы": "i", "ь": "", "э": "e", "ю": "yu",
    "я": "ya", "’": "'", "‘": "'", "ʼ": "'",
})

_AMOUNT_RE = re.compile(
    r"^\s*([0-9][0-9\s_.,]*)\s*"
    r"(mlrd|milliardov|milliarda|milliard|mln|millionov|milliona|million|ming|tisyachu|tisyachi|tisyacha|tisyach|tis|m|k|b)?"
    r"\s*(?:so'm|som|sum|uzs)?\s*$",
    re.IGNORECASE,
)

_QUICK_TX_RE = re.compile(
    r"^\s*([+-])\s*(\S+(?:\s+(?:mlrd|milliardov|milliarda|milliard|mln|millionov|milliona|million|ming|tisyachu|tisyachi|tisyacha|tisyach|tis|so'm|som|sum|uzs|"
    r"млрд|миллиардов|миллиарда|миллиард|млн|миллионов|миллиона|миллион|минг|"
    r"тысячу|тысячи|тысяча|тысяч|тыс|сўм|сум|сом))?)(?:\s+(.*))?$",
    re.IGNORECASE,
)


def _to_latin_lower(text: str) -> str:
    return to_old_latin(text).lower().translate(_CYR_UNIT_MAP)


def parse_amount(raw: str) -> float | None:
    """Parse Uzbek/Russian money strings (Latin or Cyrillic): '3mln', '50 минг', '120 тыс'."""
    if not raw or not raw.strip():
        return None
    cleaned = _to_latin_lower(raw.strip())
    match = _AMOUNT_RE.match(cleaned)
    if not match:
        return None

    num_str, unit = match.group(1), match.group(2)
    # Remove spaces and underscores used as thousand separators
    num_str = re.sub(r"[\s_]+", "", num_str)

    # Handle thousand-separator dots/commas like "2.500.000" vs decimal "3.5" or "3,5"
    if "." in num_str and "," in num_str:
        # e.g. 2,500,000.50 -> remove commas
        num_str = num_str.replace(",", "")
    elif num_str.count(".") > 1:
        num_str = num_str.replace(".", "")
    elif num_str.count(",") > 1:
        num_str = num_str.replace(",", "")
    elif "," in num_str:
        left, right = num_str.split(",", 1)
        if len(right) == 3 and not unit:
            num_str = left + right
        else:
            num_str = f"{left}.{right}"
    elif "." in num_str:
        left, right = num_str.split(".", 1)
        if len(right) == 3 and not unit and len(left) >= 1 and left != "0":
            # Likely 1.500 -> 1500 when no unit like mln is attached
            num_str = left + right

    try:
        value = float(num_str)
    except ValueError:
        return None

    if unit:
        value *= _UNIT_MULTIPLIERS[unit.lower()]

    if value <= 0:
        return None
    return round(value, 2)


def parse_quick_transaction(text: str) -> tuple[str, float, str] | None:
    """Parse '+ 3mln Oylik', '+ 3 млн зарплата', '- 45 тыс обед' into (tx_type, amount, note)."""
    stripped = text.strip()
    match = _QUICK_TX_RE.match(stripped)
    if not match:
        return None

    sign, amount_part, note = match.group(1), match.group(2), (match.group(3) or "").strip()
    amount = parse_amount(amount_part)
    if amount is None:
        return None

    tx_type = "income" if sign == "+" else "expense"
    return tx_type, amount, note


def format_money(amount: float, lang: str = DEFAULT_LANG) -> str:
    """Format UZS amounts cleanly with space thousand separators."""
    suffix = t("money_suffix", lang)
    if abs(amount - round(amount)) < 1e-6:
        return f"{int(round(amount)):,}".replace(",", " ") + f" {suffix}"
    return f"{amount:,.2f}".replace(",", " ") + f" {suffix}"


def normalize_phone(raw: str) -> str | None:
    """'90 123 45 67' / '+998 (90) 123-45-67' / Telegram contact -> '+998901234567'."""
    text = (raw or "").strip()
    if not text or not re.fullmatch(r"\+?[\d\s()\-]{7,20}", text):
        return None
    digits = re.sub(r"\D", "", text)
    if len(digits) == 9:  # Uzbek number typed without the country code
        digits = "998" + digits
    if not 10 <= len(digits) <= 15:
        return None
    return "+" + digits


def normalize_person_name(raw: str) -> str | None:
    """'  ali   valiyev ' -> 'Ali Valiyev'; None unless it is a name and a surname made of letters."""
    words = (raw or "").split()
    if len(words) < 2 or len(" ".join(words)) > 64:
        return None
    for word in words:
        letters = re.sub(r"['’ʻʼ`.\-]", "", word)
        if not letters or not letters.isalpha():
            return None
    return " ".join(w[:1].upper() + w[1:] for w in words)


def parse_reminder_time(raw: str, now: datetime) -> datetime | None:
    """Parse reminder inputs like '14:30', 'ertaga 09:00', 'эртага 09:00', 'завтра 09:00', or '2026-12-15 09:00'."""
    text = _to_latin_lower(raw.strip())
    if not text:
        return None

    # HH:MM -> today (or tomorrow if already passed)
    time_match = re.fullmatch(r"(\d{1,2}):(\d{2})", text)
    if time_match:
        hour, minute = int(time_match.group(1)), int(time_match.group(2))
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            return None
        candidate = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if candidate <= now:
            candidate += timedelta(days=1)
        return candidate

    # 'ertaga HH:MM', 'bugun HH:MM', 'zavtra HH:MM', 'segodnya HH:MM', 'poslezavtra HH:MM'
    rel_match = re.fullmatch(
        r"(bugun|segodnya|today|ertaga|zavtra|tomorrow|indin|poslezavtra)\s+(?:v\s+|at\s+)?(\d{1,2}):(\d{2})",
        text,
    )
    if rel_match:
        day_word, hour, minute = rel_match.group(1), int(rel_match.group(2)), int(rel_match.group(3))
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            return None
        offset = (
            2 if day_word in ("indin", "poslezavtra")
            else 1 if day_word in ("ertaga", "zavtra", "tomorrow")
            else 0
        )
        base = now + timedelta(days=offset)
        return base.replace(hour=hour, minute=minute, second=0, microsecond=0)

    # 'YYYY-MM-DD HH:MM' or 'DD.MM.YYYY HH:MM'
    for fmt in ("%Y-%m-%d %H:%M", "%d.%m.%Y %H:%M"):
        try:
            parsed = datetime.strptime(text, fmt)
            return parsed.replace(tzinfo=now.tzinfo)
        except ValueError:
            continue

    return None


def local_now(tz: tzinfo) -> datetime:
    """Return current timezone-aware datetime."""
    return datetime.now(tz)


def period_bounds(
    period_key: str, today: date, lang: str = DEFAULT_LANG
) -> tuple[str | None, str | None, str]:
    """Return (start_iso_date, end_iso_date, human_label) for a named period."""
    if period_key == "today":
        iso = today.isoformat()
        return iso, iso, t("period_today", lang, date=format_date_display(iso, lang=lang))
    if period_key == "month":
        start = today.replace(day=1).isoformat()
        return start, today.isoformat(), t("period_month", lang, month=today.strftime("%Y-%m"))
    if period_key == "prev_month":
        last_prev = today.replace(day=1) - timedelta(days=1)
        first_prev = last_prev.replace(day=1)
        return (
            first_prev.isoformat(),
            last_prev.isoformat(),
            t("period_prev_month", lang, month=first_prev.strftime("%Y-%m")),
        )
    if period_key == "all":
        return None, None, t("period_all", lang)
    iso = today.isoformat()
    return iso, iso, t("period_today", lang, date=format_date_display(iso, lang=lang))


def format_date_display(iso_date: str, today: date | None = None, lang: str = DEFAULT_LANG) -> str:
    """Format 'YYYY-MM-DD' as friendly 'DD.MM.YYYY' (with Bugun/Ertaga tag when `today` is given)."""
    try:
        parsed = date.fromisoformat(iso_date[:10])
    except ValueError:
        return iso_date
    formatted = parsed.strftime("%d.%m.%Y")
    if today is not None:
        if parsed == today:
            return f"{formatted} ({t('date_today_tag', lang)})"
        if parsed == today + timedelta(days=1):
            return f"{formatted} ({t('date_tomorrow_tag', lang)})"
    return formatted


_bg_tasks: set[asyncio.Task] = set()


def _track_task(coro) -> None:
    task = asyncio.create_task(coro)
    _bg_tasks.add(task)
    task.add_done_callback(_bg_tasks.discard)


@asynccontextmanager
async def chat_action_keepalive(
    bot: Any,
    chat_id: int,
    action: str = "typing",
    interval_s: float = 4.0,
) -> AsyncIterator[None]:
    """Keep Telegram's typing/upload indicator alive during long async calls (it expires in 5s)."""
    stop = asyncio.Event()

    async def _pulse() -> None:
        while not stop.is_set():
            try:
                await bot.send_chat_action(chat_id, action)
            except Exception:
                pass
            try:
                await asyncio.wait_for(stop.wait(), timeout=interval_s)
            except asyncio.TimeoutError:
                continue

    task = asyncio.create_task(_pulse())
    try:
        yield
    finally:
        stop.set()
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


@asynccontextmanager
async def delayed_loading_message(
    bot: Any,
    chat_id: int,
    text: str = "Yuklanmoqda...",
    delay_s: float = 0.6,
    action: str = "typing",
    pulse_s: float = 1.8,
) -> AsyncIterator[None]:
    """Show an animated `⏳`/`⌛️` message ONLY if work takes longer than `delay_s`.

    Fast operations (< delay_s) trigger zero extra Telegram API calls.
    The temporary message is deleted in the background so it never delays the real reply.
    """
    stop = asyncio.Event()
    loading_msg_id: int | None = None
    frames = (f"⏳ {text}", f"⌛️ {text}")

    async def _action_pulse() -> None:
        while not stop.is_set():
            try:
                await bot.send_chat_action(chat_id, action)
            except Exception:
                pass
            try:
                await asyncio.wait_for(stop.wait(), timeout=4.0)
            except asyncio.TimeoutError:
                continue

    async def _loading_pulse() -> None:
        nonlocal loading_msg_id
        try:
            await asyncio.wait_for(stop.wait(), timeout=delay_s)
            return
        except asyncio.TimeoutError:
            pass
        if stop.is_set():
            return
        try:
            sent = await bot.send_message(chat_id, frames[0])
            loading_msg_id = getattr(sent, "message_id", None)
        except Exception:
            return
        idx = 1
        while not stop.is_set() and loading_msg_id is not None:
            try:
                await asyncio.wait_for(stop.wait(), timeout=pulse_s)
                return
            except asyncio.TimeoutError:
                pass
            if stop.is_set():
                return
            try:
                await bot.edit_message_text(
                    chat_id=chat_id,
                    message_id=loading_msg_id,
                    text=frames[idx % len(frames)],
                )
            except Exception:
                return
            idx += 1

    action_task = asyncio.create_task(_action_pulse())
    msg_task = asyncio.create_task(_loading_pulse())
    try:
        yield
    finally:
        stop.set()
        action_task.cancel()
        try:
            await action_task
        except asyncio.CancelledError:
            pass

        async def _cleanup() -> None:
            # Do not cancel msg_task: if its send_message is already in flight, cancelling it
            # would leave the "⏳ Yuklanmoqda..." message in the chat forever. It exits on its
            # own once `stop` is set, then the loading message (if any) is deleted.
            try:
                await msg_task
            except Exception:
                pass
            if loading_msg_id is not None:
                try:
                    await bot.delete_message(chat_id, loading_msg_id)
                except Exception:
                    pass

        _track_task(_cleanup())
