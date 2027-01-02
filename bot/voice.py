"""Understand a voice message with Gemini: transcript + income/expense items or a plan.

Gemini hears the audio directly, so it gets amounts, names and meaning right far more
often than "speech-to-text, then keyword rules". If Gemini is not configured or fails,
the caller falls back to plain transcription + the rule-based parser in nlp.py.
"""
from __future__ import annotations

import base64
import json
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime

from aiogram import Bot

from bot.config import EXPENSE_CATEGORIES, INCOME_CATEGORIES, Config
from bot.db import DEFAULT_PLAN_CATEGORY
from bot.nlp import (
    DEBT_CATEGORIES,
    PLAN_KEYWORDS,
    ParsedTransactionItem,
    classify_category,
    parse_natural_transactions,
)
from bot.transcription import audio_mime_type, download_telegram_file, gemini_generate, transcribe_audio_bytes

logger = logging.getLogger(__name__)

PLAN_CATEGORIES: list[str] = [name for name, _ in PLAN_KEYWORDS] + [DEFAULT_PLAN_CATEGORY]

_PROMPT = """You are the brain of a personal-finance and daily-planner Telegram bot used in Uzbekistan.
The speaker may talk in Uzbek (Latin or Cyrillic), Russian, or a mix of Uzbek and Russian.
Listen carefully and return JSON only.

1. "transcript": write exactly what was said, preserving the spoken language:
   - Uzbek speech -> Uzbek Latin script (o', g', sh, ch) or Cyrillic as spoken.
   - Russian speech -> Russian Cyrillic script.
   - Mixed Uzbek-Russian -> write naturally as spoken.
   Keep personal names (Mirjalol, Sardor, Jasur, Aziz, Анвар, Саша, akam, opam...) and numbers exact.
   Write numbers as digits: "yigirma ming" / "двадцать тысяч" -> 20000, "uch yarim million" / "три с половиной миллиона" -> 3500000.
2. "kind": "finance" if the speaker reports money received or spent with an amount;
   otherwise "plan" (a task, meeting, reminder, something to do later).
3. "items" (finance only, else []): one item per separate amount. People often list several
   entries in one breath, with or without pauses, and may mix income and expense:
   "go'sht 200 ming, benzin 50 ming" or "такси 50 тысяч, обед 45 тысяч" -> two items;
   "oylik 5 million tushdi, 300 ming kommunalga to'ladim, Sardorga 500 ming qarz berdim" -> three items
   (income, expense, expense). Never merge two amounts into one item and never drop one.
   Quantities are not amounts: "2 ta non 10 ming" is ONE item of 10000. Dates and clock times
   ("15-yanvar", "soat 18 da", "3 kundan keyin") are never amounts.
   - "type": "income" (money came to the speaker) or "expense" (money left the speaker).
   - "amount": number in so'm. ming/тыс/тысяч=1000, million/mln/млн=1000000, yarim=0.5, полтора=1.5. Never 0.
   - "category": choose the best one from the lists below for that type (always exact enum string).
   - "note": 1-4 words in the speaker's language saying what/who, e.g. "non", "taksi", "Sardor", "такси", "обед".
   Rules:
   - Buying goods/services ("non oldim", "купил хлеб", "обед 45 тыс", "taksiga berdim") = expense.
   - Money received ("akamdan 100 ming oldim", "Sardor 50 ming berdi", "получил зарплату 3 млн") = income.
   - Debts are normal income/expense:
     "qarz oldim" / "взял в долг" -> income "🤝 Qarz oldim";
     "qarz berdim" / "дал в долг" -> expense "🤝 Qarz berdim";
     paying back my own debt ("qarzimni qaytardim" / "вернул долг") -> expense "🔄 Qarzimni qaytardim";
     a bank loan ("kredit oldim" / "взял кредит") -> income "🏦 Kredit oldim", a loan payment -> expense "🏦 Kredit to'lovi";
     money given "to be returned" ("50 mln berdim, 20 kundan keyin qaytaradi") is "🤝 Qarz berdim";
     a debt that already exists, no money moving now ("50 mln kreditim bor", "Sardorga 2 mln berishim kerak")
     -> expense "📋 Mening qarzim"; someone owes me ("Jasur menga 500 ming berishi kerak") -> income "📋 Menga qarzdor";
     a monthly payment plan ("oyiga 3 mln to'lashim kerak") is not an item;
     someone returned money they owed me ("qarzini qaytardi" / "вернули долг") -> income "🔄 Qarz qaytishi".
   - Salary/avans/зарплата/аванс -> "💼 Oylik maosh". If nothing fits: "➕ Boshqa kirim" / "📌 Boshqa chiqim".
   - "due" (debts only): if the speaker says when the debt comes back or must be paid back
     ("15-yanvarda qaytaradi", "ertaga soat 6 da", "bir haftadan keyin", "через 3 дня"), give that
     moment as "YYYY-MM-DD HH:MM" in local time. Now it is {now} ({weekday}). A day without a time
     -> 10:00; "soat 5" without "ertalab" means 17:00. If no moment is said, leave "due" out.
4. "plan_category" (plan only): best one from the plan list (exact enum string).
{forced}
Income categories: {income}
Expense categories: {expense}
Plan categories: {plans}
"""


@dataclass
class VoiceResult:
    transcript: str
    kind: str  # "finance" | "plan"
    items: list[ParsedTransactionItem] = field(default_factory=list)
    plan_category: str | None = None


def _schema() -> dict:
    return {
        "type": "OBJECT",
        "properties": {
            "transcript": {"type": "STRING"},
            "kind": {"type": "STRING", "enum": ["finance", "plan"]},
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
            "plan_category": {"type": "STRING", "enum": PLAN_CATEGORIES},
        },
        "required": ["transcript", "kind", "items"],
    }


def _valid_due(raw: object, now: datetime | None) -> str | None:
    """Gemini's "YYYY-MM-DD HH:MM", kept only if it is well-formed and still ahead."""
    if not raw or now is None:
        return None
    try:
        due = datetime.strptime(str(raw).strip()[:16], "%Y-%m-%d %H:%M").replace(tzinfo=now.tzinfo)
    except ValueError:
        return None
    return due.strftime("%Y-%m-%d %H:%M") if due > now else None


def parse_gemini_answer(
    data: dict, forced_tx_type: str | None = None, now: datetime | None = None
) -> VoiceResult | None:
    """Validate Gemini's JSON; drop anything outside our categories/types."""
    transcript = str(data.get("transcript") or "").strip()
    if not transcript:
        return None
    items: list[ParsedTransactionItem] = []
    for raw in data.get("items") or []:
        try:
            amount = round(float(raw.get("amount") or 0), 2)
        except (TypeError, ValueError):
            continue
        tx_type = forced_tx_type or raw.get("type")
        if amount <= 0 or tx_type not in ("income", "expense"):
            continue
        note = str(raw.get("note") or "").strip()[:150]
        allowed = INCOME_CATEGORIES if tx_type == "income" else EXPENSE_CATEGORIES
        category = raw.get("category")
        if category not in allowed:
            # The item's own note first: the transcript may mention other items ("qarz" etc.)
            default = classify_category(tx_type, "")
            category = classify_category(tx_type, note) if note else default
            if category == default and len(data.get("items") or []) == 1:
                category = classify_category(tx_type, transcript)
        due_at = _valid_due(raw.get("due"), now) if category in DEBT_CATEGORIES else None
        items.append(
            ParsedTransactionItem(tx_type=tx_type, amount=amount, category=category, note=note, due_at=due_at)
        )

    kind = "finance" if items else "plan"
    plan_category = data.get("plan_category")
    if plan_category not in PLAN_CATEGORIES:
        plan_category = None
    return VoiceResult(transcript=transcript, kind=kind, items=items, plan_category=plan_category)


async def understand_voice(
    audio_bytes: bytes,
    api_key: str,
    mime_type: str = "audio/ogg",
    forced_tx_type: str | None = None,
    timeout_s: float = 12.0,
    total_timeout_s: float = 25.0,
    now: datetime | None = None,
) -> VoiceResult | None:
    forced = ""
    if forced_tx_type:
        word = "INCOME" if forced_tx_type == "income" else "EXPENSE"
        forced = f"The user pressed the {word} button: kind is finance and every item type is {forced_tx_type}.\n"
    prompt = _PROMPT.format(
        forced=forced,
        income=", ".join(INCOME_CATEGORIES),
        expense=", ".join(EXPENSE_CATEGORIES),
        plans=", ".join(PLAN_CATEGORIES),
        now=now.strftime("%Y-%m-%d %H:%M") if now else "unknown",
        weekday=now.strftime("%A") if now else "unknown",
    )
    payload = {
        "contents": [
            {
                "parts": [
                    {"text": prompt},
                    {"inline_data": {"mime_type": mime_type, "data": base64.b64encode(audio_bytes).decode("ascii")}},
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
            api_key,
            timeout_s=timeout_s,
            total_timeout_s=total_timeout_s,
        )
        if not text:
            return None
        return parse_gemini_answer(json.loads(text), forced_tx_type, now)
    except Exception as exc:
        logger.warning("Gemini ovoz tahlili xatosi: %s", exc)
        return None


async def analyze_telegram_voice(
    bot: Bot,
    file_id: str,
    filename: str,
    config: Config,
    forced_tx_type: str | None = None,
    now: datetime | None = None,
) -> VoiceResult | None:
    """Gemini understanding first; otherwise plain speech-to-text + rule-based parser."""
    t_start = time.perf_counter()
    try:
        audio = await download_telegram_file(bot, file_id)
    except Exception as exc:
        logger.warning("Ovozli faylni yuklab bo'lmadi: %s", exc)
        return None
    if not audio:
        return None
    dl_ms = (time.perf_counter() - t_start) * 1000

    mime = audio_mime_type(filename)
    gemini_ms = 0.0
    if config.gemini_api_key:
        t_gem = time.perf_counter()
        result = await understand_voice(
            audio,
            config.gemini_api_key,
            mime,
            forced_tx_type,
            timeout_s=config.gemini_timeout_s,
            total_timeout_s=config.gemini_total_timeout_s,
            now=now,
        )
        gemini_ms = (time.perf_counter() - t_gem) * 1000
        if result:
            total_ms = (time.perf_counter() - t_start) * 1000
            if config.log_timing or total_ms >= config.slow_log_ms:
                logger.info(
                    "TIMING voice[gemini] download=%.0fms gemini=%.0fms total=%.0fms bytes=%d",
                    dl_ms, gemini_ms, total_ms, len(audio),
                )
            return result

    # Gemini already failed above, so go straight to Whisper / free Google STT
    t_stt = time.perf_counter()
    text = await transcribe_audio_bytes(audio, filename, config.openai_api_key, None)
    stt_ms = (time.perf_counter() - t_stt) * 1000
    total_ms = (time.perf_counter() - t_start) * 1000
    if config.log_timing or total_ms >= config.slow_log_ms:
        logger.info(
            "TIMING voice[fallback] download=%.0fms gemini=%.0fms stt=%.0fms total=%.0fms bytes=%d",
            dl_ms, gemini_ms, stt_ms, total_ms, len(audio),
        )
    if not text:
        return None
    items = parse_natural_transactions(text, forced_tx_type=forced_tx_type, now=now)
    return VoiceResult(transcript=text, kind="finance" if items else "plan", items=items)