"""Understand a voice message with Gemini: transcript + income/expense items or a plan.

Gemini hears the audio directly, so it gets amounts, names and meaning right far more
often than "speech-to-text, then keyword rules". If Gemini is not configured or fails,
the caller falls back to plain transcription + the rule-based parser in nlp.py.
"""
from __future__ import annotations

import base64
import json
import logging
from dataclasses import dataclass, field

from aiogram import Bot

from bot.config import EXPENSE_CATEGORIES, INCOME_CATEGORIES, Config
from bot.db import DEFAULT_PLAN_CATEGORY
from bot.nlp import PLAN_KEYWORDS, ParsedTransactionItem, classify_category, parse_natural_transactions
from bot.transcription import download_telegram_file, gemini_generate, transcribe_audio_bytes

logger = logging.getLogger(__name__)

PLAN_CATEGORIES: list[str] = [name for name, _ in PLAN_KEYWORDS] + [DEFAULT_PLAN_CATEGORY]

_PROMPT = """You are the brain of an Uzbek personal-finance and daily-planner Telegram bot.
Listen to the voice message and return JSON only.

1. "transcript": write exactly what was said, in Uzbek Latin script (o', g', sh, ch).
   Keep personal names (Mirjalol, Sardor, Jasur, Aziz, akam, opam...) and numbers exact.
   Write numbers as digits: "yigirma ming" -> 20000, "uch yarim million" -> 3500000.
2. "kind": "finance" if the speaker reports money received or spent with an amount;
   otherwise "plan" (a task, meeting, reminder, something to do later).
3. "items" (finance only, else []): one item per separate amount, e.g.
   "go'sht 200 ming, benzin 50 ming" -> two items.
   - "type": "income" (money came to the speaker) or "expense" (money left the speaker).
   - "amount": number in so'm. ming=1000, million/mln=1000000, yarim=0.5. Never 0.
   - "category": choose the best one from the lists below for that type.
   - "note": 1-4 Uzbek words saying what/who, e.g. "non", "taksi", "Sardor", "oylik".
   Rules:
   - Buying goods/services ("non oldim", "go'sht oldim", "taksiga berdim") = expense.
   - Money received from a person ("akamdan 100 ming oldim", "Sardor 50 ming berdi") = income.
   - Debts are normal income/expense: "qarz oldim" -> income "🤝 Qarz oldim";
     "qarz berdim" or "qarzimni qaytardim" -> expense "🤝 Qarz berdim";
     someone returned money they owed me -> income "🔄 Qarz qaytishi".
   - Salary/avans -> "💼 Oylik maosh". If nothing fits: "➕ Boshqa kirim" / "🎉 Dam olish / Boshqa".
4. "plan_category" (plan only): best one from the plan list.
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
                    },
                    "required": ["type", "amount", "category", "note"],
                },
            },
            "plan_category": {"type": "STRING", "enum": PLAN_CATEGORIES},
        },
        "required": ["transcript", "kind", "items"],
    }


def parse_gemini_answer(data: dict, forced_tx_type: str | None = None) -> VoiceResult | None:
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
        items.append(ParsedTransactionItem(tx_type=tx_type, amount=amount, category=category, note=note))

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
        text = await gemini_generate(payload, api_key)
        if not text:
            return None
        return parse_gemini_answer(json.loads(text), forced_tx_type)
    except Exception as exc:
        logger.warning("Gemini ovoz tahlili xatosi: %s", exc)
        return None


async def analyze_telegram_voice(
    bot: Bot,
    file_id: str,
    filename: str,
    config: Config,
    forced_tx_type: str | None = None,
) -> VoiceResult | None:
    """Gemini understanding first; otherwise plain speech-to-text + rule-based parser."""
    try:
        audio = await download_telegram_file(bot, file_id)
    except Exception as exc:
        logger.warning("Ovozli faylni yuklab bo'lmadi: %s", exc)
        return None
    if not audio:
        return None

    mime = "audio/mpeg" if filename.endswith(".mp3") else "audio/ogg"
    if config.gemini_api_key:
        result = await understand_voice(audio, config.gemini_api_key, mime, forced_tx_type)
        if result:
            return result

    # Gemini already failed above, so go straight to Whisper / free Google STT
    text = await transcribe_audio_bytes(audio, filename, config.openai_api_key, None)
    if not text:
        return None
    items = parse_natural_transactions(text, forced_tx_type=forced_tx_type)
    return VoiceResult(transcript=text, kind="finance" if items else "plan", items=items)