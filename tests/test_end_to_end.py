from __future__ import annotations

import io
import math
import struct
import wave
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import av
import openpyxl
import pytest
from aiogram import Dispatcher
from aiogram.types import (
    CallbackQuery,
    Chat,
    Message,
    Update,
    User,
    Voice,
)

from bot.config import Config, resolve_timezone
from bot.db import Database
from bot.handlers import setup_routers
from bot.scheduler import send_plan_reminder
from bot.transcription import _decode_audio_to_wav_bytes
from bot.nlp import parse_natural_transactions
from bot.utils import local_now
from bot.voice import VoiceResult


def _make_ogg_vorbis_bytes() -> bytes:
    """Create a tiny valid OGG Vorbis/Opus audio file in memory using PyAV."""
    buf = io.BytesIO()
    with av.open(buf, mode="w", format="ogg") as container:
        stream = container.add_stream("libopus", rate=48000, layout="mono")
        sample_count = 960
        for i in range(10):
            samples = [
                int(10000 * math.sin(2 * math.pi * 440 * (i * sample_count + n) / 48000))
                for n in range(sample_count)
            ]
            raw = struct.pack("<" + "h" * sample_count, *samples)
            frame = av.AudioFrame(format="s16", layout="mono", samples=sample_count)
            frame.sample_rate = 48000
            frame.pts = i * sample_count
            frame.planes[0].update(raw)
            for packet in stream.encode(frame):
                container.mux(packet)
        for packet in stream.encode(None):
            container.mux(packet)
    return buf.getvalue()


def test_pyav_ogg_opus_to_wav_decoding() -> None:
    ogg_bytes = _make_ogg_vorbis_bytes()
    wav_bytes = _decode_audio_to_wav_bytes(ogg_bytes)
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        assert wf.getnchannels() == 1
        assert wf.getsampwidth() == 2
        assert wf.getframerate() == 16000
        assert wf.getnframes() > 0


def _fake_voice(transcript: str) -> AsyncMock:
    """Voice analysis without Gemini: transcript + the rule-based parser (the fallback path)."""
    items = parse_natural_transactions(transcript)
    return AsyncMock(
        return_value=VoiceResult(transcript=transcript, kind="finance" if items else "plan", items=items)
    )


def _make_mock_bot() -> MagicMock:
    bot = MagicMock()
    bot.id = 9003482261
    sent_calls: list[dict] = []

    async def fake_call(method, **kwargs):
        sent_calls.append({"method": type(method).__name__, "data": method.model_dump()})
        return MagicMock(message_id=len(sent_calls))

    bot.side_effect = fake_call
    bot.__call__ = AsyncMock(side_effect=fake_call)
    bot.send_message = AsyncMock(side_effect=lambda **kw: sent_calls.append({"method": "send_message", **kw}))
    bot.send_voice = AsyncMock(side_effect=lambda **kw: sent_calls.append({"method": "send_voice", **kw}))
    bot.send_audio = AsyncMock(side_effect=lambda **kw: sent_calls.append({"method": "send_audio", **kw}))
    bot.send_chat_action = AsyncMock(return_value=True)
    bot.sent_calls = sent_calls
    return bot


def _msg_update(update_id: int, user: User, chat: Chat, text: str | None = None, voice: Voice | None = None) -> Update:
    msg = Message(
        message_id=update_id,
        date=datetime(2026, 12, 14, 9, 30),
        chat=chat,
        from_user=user,
        text=text,
        voice=voice,
    )
    return Update(update_id=update_id, message=msg)


@pytest.mark.asyncio
async def test_full_end_to_end_finance_plans_excel_voice_and_reminders(tmp_path: Path) -> None:
    tz = resolve_timezone("Asia/Tashkent")
    config = Config(
        bot_token="9003482261:TEST",
        db_path=tmp_path / "e2e.db",
        timezone_name="Asia/Tashkent",
        tz=tz,
        openai_api_key=None,
    )
    db = Database(config.db_path)
    await db.init()

    dp = Dispatcher()
    dp["db"] = db
    dp["config"] = config
    dp.include_router(setup_routers())

    bot = _make_mock_bot()
    user = User(id=777001, is_bot=False, first_name="Sardor", username="sardor_uz")
    chat = Chat(id=777001, type="private")

    fixed_now = datetime(2026, 12, 14, 9, 30, tzinfo=tz)

    with patch("bot.handlers.start.local_now", return_value=fixed_now), \
         patch("bot.handlers.finance.local_now", return_value=fixed_now), \
         patch("bot.handlers.plans.local_now", return_value=fixed_now):

        # 1. /start -> language picker first, welcome after a language is chosen
        await dp.feed_update(bot, _msg_update(1, user, chat, text="/start"))
        picker = bot.sent_calls[-1]["data"]
        assert "Choose a language" in picker["text"]
        assert [row[0]["callback_data"] for row in picker["reply_markup"]["inline_keyboard"]] == [
            "lang:uz_latn", "lang:uz_cyrl", "lang:ru", "lang:en",
        ]
        start_msg = Message(message_id=1, date=fixed_now, chat=chat, from_user=user, text=picker["text"])
        await dp.feed_update(bot, Update(update_id=101, callback_query=CallbackQuery(
            id="cb_lang", from_user=user, chat_instance="ci1", message=start_msg, data="lang:uz_latn",
        )))
        assert await db.get_user_lang(user.id) == "uz_latn"
        welcome = [c for c in bot.sent_calls if c["method"] == "SendMessage"][-1]["data"]["text"]
        assert welcome.startswith("Assalomu alaykum")

        # Second /start: language is remembered, no picker
        await dp.feed_update(bot, _msg_update(102, user, chat, text="/start"))
        assert bot.sent_calls[-1]["data"]["text"].startswith("Assalomu alaykum")

        # 2. Category-free natural text income & expenses
        await dp.feed_update(bot, _msg_update(2, user, chat, text="3mln oylik kirim"))
        await dp.feed_update(bot, _msg_update(3, user, chat, text="10 ming taxi"))
        await dp.feed_update(bot, _msg_update(4, user, chat, text="120ming bozorlik, 45ming dori"))

        summary = await db.get_balance_summary(user.id)
        assert summary.total_income == 3_000_000
        assert summary.total_expense == 175_000
        assert summary.balance == 2_825_000

        # 3. Natural text plan (today 15:00 -> remind 14:30, auto-categorized)
        await dp.feed_update(
            bot,
            _msg_update(5, user, chat, text="Bugun soat 15:00 da ofisda bo'lishim kerak"),
        )
        # 4. Natural text plan (tomorrow 10:00 -> remind tomorrow 09:30, auto-categorized)
        await dp.feed_update(
            bot,
            _msg_update(6, user, chat, text="Ertaga soat 10 da Anvar bilan ko'rishishim kerak"),
        )

        # 5. Voice messages for BOTH finance AND plan
        voice_obj = Voice(file_id="VOICE_FILE_1", file_unique_id="u1", duration=3)
        with patch("bot.handlers.plans.analyze_telegram_voice", new=_fake_voice("ellik ming ovqatga chiqim")):
            await dp.feed_update(bot, _msg_update(7, user, chat, voice=voice_obj))

        voice_plan = Voice(file_id="VOICE_FILE_2", file_unique_id="u2", duration=4)
        with patch("bot.handlers.plans.analyze_telegram_voice", new=_fake_voice("ertaga soat 16:00 da klinika ko'rigi")):
            await dp.feed_update(bot, _msg_update(8, user, chat, voice=voice_plan))

        # Verify voice finance added 50,000 expense
        summary_after_voice = await db.get_balance_summary(user.id)
        assert summary_after_voice.total_expense == 225_000
        assert summary_after_voice.balance == 2_775_000

        # Verify plans (2 text + 1 voice)
        all_plans = await db.get_plans(user.id)
        assert len(all_plans) == 3
        assert all_plans[0].plan_date == "2026-12-14"
        assert all_plans[0].category == "💼 Ish / Vazifa"
        assert all_plans[0].remind_at == "2026-12-14 14:30"

        assert all_plans[1].plan_date == "2026-12-15"
        assert all_plans[1].category == "🤝 Uchrashuv"
        assert all_plans[1].remind_at == "2026-12-15 09:30"

        assert all_plans[2].plan_date == "2026-12-15"
        assert all_plans[2].kind == "voice"
        assert all_plans[2].category == "🏥 Sog'liq / Shifokor"
        assert all_plans[2].remind_at == "2026-12-15 15:30"

        # 6. Menu navigation works cleanly even inside FinanceForm.waiting_smart_entry
        await dp.feed_update(bot, _msg_update(9, user, chat, text="💸 Chiqim"))
        await dp.feed_update(bot, _msg_update(10, user, chat, text="📊 Balans va Hisobot"))
        assert "2 775 000 so'm" in bot.sent_calls[-1]["data"]["text"]

        # 7. Excel export callback inside Balans va Hisobot
        bal_msg = Message(message_id=100, date=fixed_now, chat=chat, from_user=user, text="balance")
        cb = CallbackQuery(
            id="cb_excel_1",
            from_user=user,
            chat_instance="ci1",
            message=bal_msg,
            data="excel:month",
        )
        await dp.feed_update(bot, Update(update_id=11, callback_query=cb))

        # Check SendDocument was called with valid .xlsx
        doc_calls = [c for c in bot.sent_calls if c["method"] == "SendDocument"]
        assert len(doc_calls) == 1

        # 8. Edit transaction note (fix misheard name) & edit plan text
        txs = await db.get_transactions(user.id)
        first_tx_id = txs[-1].id
        await dp.feed_update(
            bot,
            Update(
                update_id=12,
                callback_query=CallbackQuery(
                    id="cb_txedit",
                    from_user=user,
                    chat_instance="ci1",
                    message=bal_msg,
                    data=f"txedit:{first_tx_id}",
                ),
            ),
        )
        await dp.feed_update(bot, _msg_update(13, user, chat, text="Mirjaloldan"))
        updated_tx = [t for t in await db.get_transactions(user.id) if t.id == first_tx_id][0]
        assert updated_tx.note == "Mirjaloldan"

        # 9. Reminder loop delivery check at 14:30
        due = await db.get_due_reminders("2026-12-14 14:30")
        assert len(due) == 1
        await send_plan_reminder(bot, due[0])
        await db.mark_reminded(due[0].id)
        assert await db.get_due_reminders("2026-12-14 14:30") == []

        # 10. /reset clears user transactions & plans after confirmation
        await dp.feed_update(bot, _msg_update(14, user, chat, text="/reset"))
        await dp.feed_update(
            bot,
            Update(
                update_id=15,
                callback_query=CallbackQuery(
                    id="cb_reset",
                    from_user=user,
                    chat_instance="ci1",
                    message=bal_msg,
                    data="reset:confirm",
                ),
            ),
        )
        assert await db.get_transactions(user.id) == []
        assert await db.get_plans(user.id) == []
