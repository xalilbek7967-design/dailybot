"""Understand a photo with Gemini: a receipt, a written list of expenses, a bank SMS, a to-do list.

Gemini reads the picture and returns income/expense items and/or plans. Items go through
the same validation as voice answers; plans are turned back into a short sentence and
parsed by `parse_natural_plan`, so dates, times, "every day" and reminders work the same
as for typed plans.
"""
from __future__ import annotations

import base64
import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime

from aiogram import Bot

from bot.config import EXPENSE_CATEGORIES, INCOME_CATEGORIES, Config
from bot.nlp import ParsedPlan, ParsedTransactionItem, parse_natural_plan
from bot.transcription import download_telegram_file, gemini_generate
from bot.voice import parse_gemini_answer

logger = logging.getLogger(__name__)

_PROMPT = """You are the brain of a personal-finance and daily-planner Telegram bot used in Uzbekistan.
The user sent a PHOTO. It may be a shop receipt, a handwritten or typed list of expenses or
income, a bank / Click / Payme / SMS screenshot, a to-do list or a daily schedule.
Texts may be in Uzbek (old or new Latin: ş ç ğ ö, or Cyrillic), Russian or English.
Now it is {now} ({weekday}). Return JSON only.

1. "transcript": the meaningful text you read, short (max ~400 characters), in its own language.
2. "items": money entries, one per amount, in the order they appear.
   - A shop receipt is ONE expense with the TOTAL sum (not each line); note = shop name or main goods.
   - A list like "non 5000, go'sht 120 000, taksi 20 ming" -> one item per line.
   - A bank/card SMS: money in (zachislenie, popolnenie, kirim, +) = income; money out (spisanie, oplata, -) = expense.
   - "type": "income" | "expense"; "amount": number in so'm (ming/тыс = 1000, mln/млн = 1000000); never 0.
   - "category": best one from the lists below (exact string); "note": 1-4 words.
   - Debts: "qarz berdim" -> expense "🤝 Qarz berdim"; "qarz oldim" -> income "🤝 Qarz oldim";
     returned to me -> income "🔄 Qarz qaytishi"; I paid my debt back -> expense "🔄 Qarzimni qaytardim".
     Bank loan received -> income "🏦 Kredit oldim"; loan payment -> expense "🏦 Kredit to'lovi".
     A debt that already exists (no money moving now) -> expense "📋 Mening qarzim"; someone owes me -> income "📋 Menga qarzdor".
     If a return day is written, give "due" as "YYYY-MM-DD HH:MM" (day only -> 10:00).
   - Quantities ("2 ta", "1 kg") and dates/times are never amounts.
3. "plans": tasks to do, one per task line, in order (empty if none). For each:
   - "text": the task as written (short), in its own language;
   - "date": "YYYY-MM-DD" if a day is written (today/tomorrow resolved from now), else omit;
   - "time": "HH:MM" 24h if a time is written, else omit;
   - "daily": true if it repeats every day ("har kuni", "каждый день", "every day").
4. A photo with nothing about money or tasks: items = [] and plans = [].
{caption}
Income categories: {income}
Expense categories: {expense}
"""


@dataclass
class ImageResult:
    transcript: str
    items: list[ParsedTransactionItem] = field(default_factory=list)
    plans: list[tuple[str, ParsedPlan]] = field(default_factory=list)  # (task text, parsed)


def _schema() -> dict:
    return {
        "type": "OBJECT",
        "properties": {
            "transcript": {"type": "STRING"},
            "items": {
                "type": "ARRAY",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "type": {"type": "STRING", "enum": ["income", "expense"]},
                        "amount": {"type": "NUMBER"},
                        "category": {"type": "STRING", "enum": INCOME_CATEGORIES + EXPENSE_CATEGORIES},
                        "note": {"type": "STRING"},
                        "due": {"type": "STRING"},
                    },
                    "required": ["type", "amount", "category", "note"],
                },
            },
            "plans": {
                "type": "ARRAY",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "text": {"type": "STRING"},
                        "date": {"type": "STRING"},
                        "time": {"type": "STRING"},
                        "daily": {"type": "BOOLEAN"},
                    },
                    "required": ["text"],
                },
            },
        },
        "required": ["transcript", "items", "plans"],
    }


def parse_image_answer(data: dict, now: datetime) -> ImageResult:
    """Validate Gemini's JSON for a photo; plans are re-parsed like typed plans."""
    transcript = str(data.get("transcript") or "").strip()[:600]
    voice = parse_gemini_answer({**data, "transcript": transcript or "-"}, None, now)
    items = voice.items if voice else []

    plans: list[tuple[str, ParsedPlan]] = []
    for raw in data.get("plans") or []:
        text = str(raw.get("text") or "").strip()[:500]
        if not text:
            continue
        phrase = [text]
        date = str(raw.get("date") or "").strip()
        time_ = str(raw.get("time") or "").strip()
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
            phrase.append(date)
        if re.fullmatch(r"\d{1,2}:\d{2}", time_):
            phrase.append(time_)
        if raw.get("daily"):
            phrase.insert(0, "har kuni")
        plans.append((text, parse_natural_plan(" ".join(phrase), now)))
    return ImageResult(transcript=transcript, items=items, plans=plans[:20])


async def understand_image(
    image: bytes,
    config: Config,
    now: datetime,
    mime_type: str = "image/jpeg",
    caption: str = "",
) -> ImageResult | None:
    if not config.gemini_api_key:
        return None
    prompt = _PROMPT.format(
        now=now.strftime("%Y-%m-%d %H:%M"),
        weekday=now.strftime("%A"),
        caption=f'The user also wrote this caption: "{caption}"\n' if caption else "",
        income=", ".join(INCOME_CATEGORIES),
        expense=", ".join(EXPENSE_CATEGORIES),
    )
    payload = {
        "contents": [
            {
                "parts": [
                    {"text": prompt},
                    {"inline_data": {"mime_type": mime_type, "data": base64.b64encode(image).decode("ascii")}},
                ]
            }
        ],
        "generationConfig": {
            "temperature": 0.0,
            "responseMimeType": "application/json",
            "responseSchema": _schema(),
        },
    }
    try:
        text = await gemini_generate(
            payload,
            config.gemini_api_key,
            timeout_s=max(config.gemini_timeout_s, 20.0),
            total_timeout_s=max(config.gemini_total_timeout_s, 40.0),
        )
        if not text:
            return None
        return parse_image_answer(json.loads(text), now)
    except Exception as exc:
        logger.warning("Gemini rasm tahlili xatosi: %s", exc)
        return None


async def analyze_telegram_image(
    bot: Bot, file_id: str, config: Config, now: datetime, mime_type: str = "image/jpeg", caption: str = ""
) -> ImageResult | None:
    try:
        image = await download_telegram_file(bot, file_id)
    except Exception as exc:
        logger.warning("Rasmni yuklab bo'lmadi: %s", exc)
        return None
    if not image:
        return None
    return await understand_image(image, config, now, mime_type, caption)
