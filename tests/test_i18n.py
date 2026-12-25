"""Language picker and per-user language, driven through the real dispatcher with a fake bot."""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from aiogram import Dispatcher
from aiogram.types import CallbackQuery, Chat, Message, Update, User

from bot.config import EXPENSE_CATEGORIES, INCOME_CATEGORIES, Config, resolve_timezone
from bot.db import Database
from bot.handlers import setup_routers
from bot.i18n import SUPPORTED_LANGUAGES, i18n
from bot.voice import PLAN_CATEGORIES

ROOT = Path(__file__).resolve().parent.parent


def test_every_language_has_every_key() -> None:
    files = {lang: json.loads((ROOT / "locales" / f"{lang}.json").read_text(encoding="utf-8")) for lang in SUPPORTED_LANGUAGES}
    base = {k for k in files["uz_latn"] if not k.startswith("cat:")}
    for lang, data in files.items():
        assert base <= set(data), f"{lang} is missing {sorted(base - set(data))}"
    # Every key the code asks for exists
    used: set[str] = set()
    for py in (ROOT / "bot").rglob("*.py"):
        used |= set(re.findall(r"""\bt\(\s*["']([a-z0-9_]+)["']""", py.read_text(encoding="utf-8")))
    assert used and used <= base, f"missing keys: {sorted(used - base)}"
    # Every built-in category has a translation in the other languages
    for lang in ("uz_cyrl", "ru", "en"):
        for cat in INCOME_CATEGORIES + EXPENSE_CATEGORIES + PLAN_CATEGORIES:
            assert i18n.category(cat, lang) != cat, (lang, cat)


def _fake_bot() -> MagicMock:
    bot = MagicMock()
    bot.id = 1
    bot.calls = []

    async def fake_call(method, **_):
        bot.calls.append((type(method).__name__, method.model_dump()))
        return MagicMock(message_id=len(bot.calls))

    bot.side_effect = fake_call
    return bot


def _texts(bot: MagicMock) -> list[str]:
    return [c[1].get("text") or "" for c in bot.calls if c[0] in ("SendMessage", "EditMessageText")]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "lang, expense_btn, entry, saved, money, category, report",
    [
        ("ru", "💸 Расход", "такси 50 тыс", "Сохранено", "50 000 сум", "🚕 Транспорт / Проезд", "Финансовый отчёт"),
        ("en", "💸 Expense", "50k taxi", "Saved", "50 000 UZS", "🚕 Transport", "Financial report"),
        ("uz_cyrl", "💸 Чиқим", "50минг такси", "Сақланди", "50 000 сўм", "🚕 Транспорт / Йўлкира", "Молиявий ҳисобот"),
    ],
)
async def test_bot_answers_in_chosen_language(
    tmp_path: Path, lang, expense_btn, entry, saved, money, category, report
) -> None:
    config = Config(bot_token="1:T", db_path=tmp_path / "l.db", timezone_name="Asia/Tashkent",
                    tz=resolve_timezone("Asia/Tashkent"), openai_api_key=None)
    db = Database(config.db_path)
    await db.init()
    dp = Dispatcher()
    dp["db"], dp["config"] = db, config
    dp.include_router(setup_routers())
    bot = _fake_bot()
    user = User(id=42, is_bot=False, first_name="Ivan")
    chat = Chat(id=42, type="private")
    date = datetime(2026, 12, 21, 10, 0)

    def msg(n: int, text: str) -> Update:
        return Update(update_id=n, message=Message(message_id=n, date=date, chat=chat, from_user=user, text=text))

    try:
        await dp.feed_update(bot, msg(1, "/start"))
        assert "Choose a language" in _texts(bot)[-1]

        picker = Message(message_id=1, date=date, chat=chat, from_user=user, text="x")
        await dp.feed_update(bot, Update(update_id=2, callback_query=CallbackQuery(
            id="c", from_user=user, chat_instance="ci", message=picker, data=f"lang:{lang}")))
        assert await db.get_user_lang(user.id) == lang
        assert i18n.get("lang_changed", lang) in _texts(bot)

        # Main menu buttons come back in the chosen language
        menu = [c for c in bot.calls if c[0] == "SendMessage"][-1][1]["reply_markup"]["keyboard"]
        assert menu[0][1]["text"] == expense_btn

        await dp.feed_update(bot, msg(3, expense_btn))
        assert _texts(bot)[-1] == i18n.get("expense_prompt", lang)

        await dp.feed_update(bot, msg(4, entry))
        reply = _texts(bot)[-1]
        assert saved in reply and money in reply and category in reply

        await dp.feed_update(bot, msg(5, i18n.get("btn_balance", lang)))
        assert report in _texts(bot)[-1]
    finally:
        await db.close()
