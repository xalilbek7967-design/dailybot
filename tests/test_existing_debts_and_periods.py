"""Existing debts ("kreditim bor") stay out of the balance; each period shows only its own data."""
from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import pytest

from bot.config import resolve_timezone
from bot.db import Database
from bot.handlers.finance import _build_balance_report
from bot.middlewares import _sub_cache, forget_subscription
from bot.nlp import parse_natural_transactions

TZ = resolve_timezone("Asia/Tashkent")
NOW = datetime(2027, 1, 2, 20, 0, tzinfo=TZ)


def _short(text: str) -> list[tuple[str, int, str]]:
    return [(i.tx_type, int(i.amount), i.category) for i in parse_natural_transactions(text, now=NOW)]


@pytest.mark.parametrize(
    "text, expected",
    [
        ("50 mln kreditim bor", [("expense", 50_000_000, "📋 Mening qarzim")]),
        # The monthly payment plan is not an entry, and "to'lashim" is not "shim" (trousers)
        ("bankdan 50 million kreditim bor, oyiga 3 million to'lashim kerak", [("expense", 50_000_000, "📋 Mening qarzim")]),
        ("Sardorga 2 mln berishim kerak", [("expense", 2_000_000, "📋 Mening qarzim")]),
        ("Jasur menga 500 ming berishi kerak", [("income", 500_000, "📋 Menga qarzdor")]),
        ("Sardorning mendan 1 mln qarzi bor", [("income", 1_000_000, "📋 Menga qarzdor")]),
        ("50 mln kredit oldim", [("income", 50_000_000, "🏦 Kredit oldim")]),
        ("kredit uchun 3 mln to'ladim", [("expense", 3_000_000, "🏦 Kredit to'lovi")]),
        ("shimga 200 ming", [("expense", 200_000, "🛒 Xaridlar / Kiyim")]),
    ],
)
def test_existing_debts_are_not_money_moving(text: str, expected: list) -> None:
    assert _short(text) == expected


@pytest.mark.asyncio
async def test_balance_and_periods(tmp_path: Path) -> None:
    db = Database(tmp_path / "e.db")
    await db.init()
    uid = 7
    try:
        rows = [
            ("expense", 50_000_000, "📋 Mening qarzim", "kredit", "2027-01-02 09:00:00"),
            ("expense", 3_000_000, "🏦 Kredit to'lovi", "kreditga", "2027-01-02 10:00:00"),
            ("income", 5_000_000, "💼 Oylik maosh", "oylik", "2027-01-02 11:00:00"),
            ("expense", 100_000, "🍔 Ovqat / Oziq-ovqat", "bozor", "2026-12-15 12:00:00"),
            ("expense", 400_000, "🤝 Qarz berdim", "Sardorga", "2026-12-20 12:00:00"),
        ]
        for tx_type, amount, cat, note, when in rows:
            await db.add_transaction(uid, tx_type, amount, cat, note, when)

        # "kreditim bor" changes no balance: today = +5 000 000 - 3 000 000
        summary = await db.get_balance_summary(uid, "2027-01-02", "2027-01-02")
        assert summary.total_income == 5_000_000 and summary.total_expense == 3_000_000

        today, _ = await _build_balance_report(db, uid, "today", date(2027, 1, 2), "uz_latn")
        assert "Kredit: <b>47 000 000 söm</b>" in today  # 50 mln owed - 3 mln paid
        assert "bozor" not in today and "Sardor" not in today  # December stays in December

        prev, _ = await _build_balance_report(db, uid, "prev_month", date(2027, 1, 2), "uz_latn")
        assert "Sardor: <b>400 000 söm</b>" in prev and "Kredit" not in prev
        assert "Ovqat" in prev and "Oylik" not in prev

        everything, _ = await _build_balance_report(db, uid, "all", date(2027, 1, 2), "uz_latn")
        assert "Sardor" in everything and "Kredit: <b>47 000 000 söm</b>" in everything
    finally:
        await db.close()


def test_leaving_the_channel_drops_the_cached_subscription() -> None:
    _sub_cache[123] = 1e18
    forget_subscription(123)
    assert 123 not in _sub_cache


SCREENSHOT = (
    "Meni avo bankdan 5 milion 581 ming qarzim bor .\n"
    "Oylik to'lov 448 ming so'm men shu sumani har oy to'layman .8-yanvargacha to'lashim kerak soat 10:00 da eslat"
)


def test_users_screenshot_message_is_understood() -> None:
    from bot.debts import summarize_debts
    from bot.db import Transaction

    reminders: list = []
    items = parse_natural_transactions(SCREENSHOT, now=NOW, payment_reminders=reminders)
    # "5 milion 581 ming" is one amount, and it is a debt that already exists (no income)
    assert [(i.tx_type, int(i.amount), i.category) for i in items] == [("expense", 5_581_000, "📋 Mening qarzim")]
    debts = summarize_debts([Transaction(1, 1, "expense", 5_581_000, items[0].category, items[0].note, "x")])
    assert debts.borrowed == [("Bank", 5_581_000)]
    # The monthly 448 000 payment is a reminder on the 8th at 10:00, not salary
    (rem,) = reminders
    assert (rem.amount, rem.due_at, rem.monthly) == (448_000, "2027-01-08 10:00", True)


@pytest.mark.asyncio
async def test_screenshot_message_through_the_bot_and_monthly_repeat(tmp_path: Path) -> None:
    from unittest.mock import MagicMock

    from aiogram import Dispatcher
    from aiogram.types import Chat, Message, Update, User

    from bot.config import Config
    from bot.db import REPEAT_MONTHLY
    from bot.handlers import setup_routers
    from bot.scheduler import _after_reminder

    config = Config(bot_token="1:T", db_path=tmp_path / "s.db", timezone_name="Asia/Tashkent", tz=TZ,
                    openai_api_key=None)
    db = Database(config.db_path)
    await db.init()
    user = User(id=55, is_bot=False, first_name="Ali")
    await db.set_user_lang(user.id, "uz_latn", "2027-01-02 10:00:00")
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
    try:
        await dp.feed_update(bot, Update(update_id=1, message=Message(
            message_id=1, date=datetime(2027, 1, 2, 21, 49), chat=Chat(id=55, type="private"),
            from_user=user, text=SCREENSHOT)))
        reply = [c[1] for c in bot.calls if c[0] == "SendMessage"][-1]["text"]
        assert "5 581 000 söm" in reply and "📋" in reply and "Har oyning" in reply and "448 000 söm" in reply
        assert "Kirim:" not in reply  # nothing here is income
        summary = await db.get_balance_summary(user.id)
        assert summary.total_income == 0 and summary.total_expense == 0

        (plan,) = await db.get_plans(user.id)
        assert plan.repeat_daily == REPEAT_MONTHLY and plan.remind_at.endswith("-01-08 10:00")
        # After it rings it moves to the same day and time next month
        fired = datetime.strptime(plan.remind_at, "%Y-%m-%d %H:%M").replace(tzinfo=TZ)
        await _after_reminder(db, plan, fired)
        moved = await db.get_plan(user.id, plan.id)
        assert moved.remind_at.endswith("-02-08 10:00") and not moved.reminded
    finally:
        await db.close()


def test_long_spoken_purchases() -> None:
    from bot.nlp import amounts_missing

    # Every purchase that has its amount becomes its own expense in the right category
    assert _short("500 million so'mga moshin oldim, 20 million so'mga tuning qildim, "
                  "3 million so'mga uyga oziq-ovqat, 8 million so'mga televizor oldim, 6 million so'mga kirmoshin") == [
        ("expense", 500_000_000, "🚕 Transport / Yo'lkira"),
        ("expense", 20_000_000, "🚕 Transport / Yo'lkira"),
        ("expense", 3_000_000, "🍔 Ovqat / Oziq-ovqat"),
        ("expense", 8_000_000, "🛒 Xaridlar / Kiyim"),
        ("expense", 6_000_000, "🛒 Xaridlar / Kiyim"),
    ]
    # Speech-to-text dropped numbers: the one amount left is about the car, and the user is warned
    heard = "500 million so'mga moshin oldimga tuning qildim so'mga uyga mayda-chuyda oziq-ovqat televizor"
    (item,) = parse_natural_transactions(heard, now=NOW)
    assert item.category == "🚕 Transport / Yo'lkira" and "oziq-ovqat" not in item.note
    assert amounts_missing(heard) and not amounts_missing("ellik ming so'mga non, 5 mln 581 ming")
