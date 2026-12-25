from __future__ import annotations

import asyncio
import re
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, tzinfo
from typing import Any, AsyncIterator

_UNIT_MULTIPLIERS: dict[str, float] = {
    "mlrd": 1_000_000_000,
    "milliard": 1_000_000_000,
    "b": 1_000_000_000,
    "mln": 1_000_000,
    "million": 1_000_000,
    "m": 1_000_000,
    "ming": 1_000,
    "k": 1_000,
}

_AMOUNT_RE = re.compile(
    r"^\s*([0-9][0-9\s_.,]*)\s*(mlrd|milliard|mln|million|ming|m|k|b)?\s*(?:so'm|som|uzs)?\s*$",
    re.IGNORECASE,
)

_QUICK_TX_RE = re.compile(r"^\s*([+-])\s*(\S+(?:\s+(?:mlrd|milliard|mln|million|ming|so'm|som|uzs))?)(?:\s+(.*))?$", re.IGNORECASE)


def parse_amount(raw: str) -> float | None:
    """Parse Uzbek-friendly money strings like '3mln', '50 ming', '2 500 000', '1.5mln'."""
    if not raw or not raw.strip():
        return None
    cleaned = raw.strip().lower()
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
    """Parse '+ 3mln Oylik' or '- 45ming Tushlik' into (tx_type, amount, note)."""
    match = _QUICK_TX_RE.match(text.strip())
    if not match:
        return None

    sign, amount_part, note = match.group(1), match.group(2), (match.group(3) or "").strip()
    amount = parse_amount(amount_part)
    if amount is None:
        return None

    tx_type = "income" if sign == "+" else "expense"
    return tx_type, amount, note


def format_money(amount: float) -> str:
    """Format UZS amounts cleanly with space thousand separators."""
    if abs(amount - round(amount)) < 1e-6:
        return f"{int(round(amount)):,}".replace(",", " ") + " so'm"
    return f"{amount:,.2f}".replace(",", " ") + " so'm"


def parse_reminder_time(raw: str, now: datetime) -> datetime | None:
    """Parse reminder inputs like '14:30', 'ertaga 09:00', or '2026-12-15 09:00'."""
    text = raw.strip().lower()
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

    # 'ertaga HH:MM' or 'bugun HH:MM'
    rel_match = re.fullmatch(r"(bugun|ertaga)\s+(\d{1,2}):(\d{2})", text)
    if rel_match:
        day_word, hour, minute = rel_match.group(1), int(rel_match.group(2)), int(rel_match.group(3))
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            return None
        base = now + timedelta(days=1 if day_word == "ertaga" else 0)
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


def period_bounds(period_key: str, today: date) -> tuple[str | None, str | None, str]:
    """Return (start_iso_date, end_iso_date, human_label) for a named period."""
    if period_key == "today":
        iso = today.isoformat()
        return iso, iso, f"Bugun ({iso})"
    if period_key == "month":
        start = today.replace(day=1).isoformat()
        return start, today.isoformat(), f"Shu oy ({today.strftime('%Y-%m')})"
    if period_key == "30days":
        start = (today - timedelta(days=29)).isoformat()
        return start, today.isoformat(), f"Oxirgi 30 kun ({start} — {today.isoformat()})"
    return None, None, "Barcha davr"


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
        for t in (action_task, msg_task):
            t.cancel()
        for t in (action_task, msg_task):
            try:
                await t
            except asyncio.CancelledError:
                pass
        if loading_msg_id is not None:
            msg_id = loading_msg_id

            async def _delete_later() -> None:
                try:
                    await bot.delete_message(chat_id, msg_id)
                except Exception:
                    pass

            _track_task(_delete_later())
