"""A photo (receipt, expense list, to-do list) read by Gemini and saved like text or voice."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram import Dispatcher
from aiogram.types import CallbackQuery, Chat, Message, PhotoSize, Update, User

import bot.vision as vision
from bot.config import Config, resolve_timezone
from bot.db import Database
from bot.handlers import setup_routers

TZ = resolve_timezone("Asia/Tashkent")
USER = User(id=900, is_bot=False, first_name="Jasur")
GEMINI_JSON = {
    "transcript": "non 5000, taksi 20 ming; har kuni soat 9 kitob o'qish; ertaga soat 15:00 bankka borish",
    "items": [
        {"type": "expense", "amount": 5000, "category": "🍔 Ovqat / Oziq-ovqat", "note": "non"},
        {"type": "expense", "amount": 20000, "category": "🚕 Transport / Yo'lkira", "note": "taksi"},
    ],
    "plans": [
        {"text": "kitob o'qish", "time": "09:00", "daily": True},
        {"text": "bankka borish", "date": "2027-01-03", "time": "15:00"},
    ],
}


def test_parse_image_answer_turns_plans_into_reminders() -> None:
    now = datetime(2027, 1, 2, 20, 0, tzinfo=TZ)
    result = vision.parse_image_answer(GEMINI_JSON, now)
    assert [(i.tx_type, i.amount, i.category) for i in result.items] == [
        ("expense", 5000.0, "🍔 Ovqat / Oziq-ovqat"),
        ("expense", 20000.0, "🚕 Transport / Yo'lkira"),
    ]
    (book_text, book), (bank_text, bank) = result.plans
    assert book_text == "kitob o'qish" and book.repeat_daily and book.remind_at == "2027-01-03 09:00"
    assert bank_text == "bankka borish" and not bank.repeat_daily and bank.remind_at == "2027-01-03 14:30"


@pytest.mark.asyncio
async def test_photo_is_saved_and_cancelled_with_one_button(tmp_path: Path, monkeypatch) -> None:
    config = Config(bot_token="1:T", db_path=tmp_path / "p.db", timezone_name="Asia/Tashkent", tz=TZ,
                    openai_api_key=None, gemini_api_key="test-key")
    db = Database(config.db_path)
    await db.init()
    await db.set_user_lang(USER.id, "uz_latn", "2027-01-02 10:00:00")
    monkeypatch.setattr(vision, "download_telegram_file", AsyncMock(return_value=b"\xff\xd8fakejpeg"))
    monkeypatch.setattr(vision, "gemini_generate", AsyncMock(return_value=json.dumps(GEMINI_JSON)))

    dp = Dispatcher()
    dp["db"], dp["config"] = db, config
    dp.include_router(setup_routers())
    bot = MagicMock()
    bot.id = 1
    bot.calls = []

    async def fake_call(method, **_):
        bot.calls.append((type(method).__name__, method.model_dump()))
        return MagicMock(message_id=len(bot.calls))

    bot.side_effect = fake_call
    chat = Chat(id=USER.id, type="private")
    photo = [PhotoSize(file_id="small", file_unique_id="s", width=90, height=90),
             PhotoSize(file_id="big", file_unique_id="b", width=1280, height=960)]
    try:
        await dp.feed_update(bot, Update(update_id=1, message=Message(
            message_id=1, date=datetime(2027, 1, 2, 10, 0), chat=chat, from_user=USER, photo=photo)))
        # The largest size is read
        assert vision.download_telegram_file.await_args.args[1] == "big"
        sent = [c[1] for c in bot.calls if c[0] == "SendMessage"]
        finance, plans_msg = sent[-2], sent[-1]
        assert "Rasmdan öqildi" in finance["text"] and "5 000 söm" in finance["text"]
        assert (await db.get_balance_summary(USER.id)).total_expense == 25000
        assert "2 ta reja" in plans_msg["text"] and "🔁" in plans_msg["text"]
        cancel = plans_msg["reply_markup"]["inline_keyboard"]
        assert len(cancel) == 1 and cancel[0][0]["callback_data"].startswith("pundo:")
        assert len(await db.get_plans(USER.id)) == 2

        await dp.feed_update(bot, Update(update_id=2, callback_query=CallbackQuery(
            id="c", from_user=USER, chat_instance="ci", data=cancel[0][0]["callback_data"],
            message=Message(message_id=5, date=datetime(2027, 1, 2, 10, 0), chat=chat, text="x"))))
        assert await db.get_plans(USER.id) == []
    finally:
        await db.close()
