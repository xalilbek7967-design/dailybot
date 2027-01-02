"""Debts list in the balance report, daily-repeating plans, the 21:00 report and the new Uzbek alphabet."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from bot.config import resolve_timezone
from bot.db import Database
from bot.handlers.finance import _build_balance_report
from bot.i18n import i18n, to_new_latin, to_old_latin
from bot.keyboards import BTN_EXPENSE
from bot.nlp import parse_natural_plan, parse_natural_transactions
from bot.scheduler import _after_reminder, _maybe_send_daily_digests

TZ = resolve_timezone("Asia/Tashkent")
NOW = datetime(2027, 1, 2, 20, 0, tzinfo=TZ)


def _short(text: str) -> list[tuple[str, int, str]]:
    return [(i.tx_type, int(i.amount), i.category) for i in parse_natural_transactions(text, now=NOW)]


def test_users_own_examples_get_the_right_categories() -> None:
    assert _short("500 ming oylik oldim, akam 300 ming qarzini qaytardi, Jasurdan 1 mln qarz oldim") == [
        ("income", 500_000, "💼 Oylik maosh"),
        ("income", 300_000, "🔄 Qarz qaytishi"),
        ("income", 1_000_000, "🤝 Qarz oldim"),
    ]
    # "200 mingga", "50 ming so'mga" = paid for: expenses, whole amounts
    assert _short("200 mingga bozorlik qildim, 500 mingga yana nimadir qildim, 15 mingga ko'ylak, 50 ming so'mga kola oldim") == [
        ("expense", 200_000, "🍔 Ovqat / Oziq-ovqat"),
        ("expense", 500_000, "📌 Boshqa chiqim"),
        ("expense", 15_000, "🛒 Xaridlar / Kiyim"),
        ("expense", 50_000, "🍔 Ovqat / Oziq-ovqat"),
    ]
    assert _short("500 mingga mashinani sotdim") == [("income", 500_000, "📈 Biznes / Savdo")]
    assert _short("Anvarga qarzimni qaytardim 100 ming") == [("expense", 100_000, "🔄 Qarzimni qaytardim")]


def test_new_alphabet_in_and_out() -> None:
    assert to_new_latin("O'zbekcha choy, shahar, g'alaba, ta'lim") == "Özbekça çoy, şahar, ğalaba, taʼlim"
    # Markup, placeholders and commands are never respelled
    assert to_new_latin("<b>{name}</b> /reset @shoh_bot") == "<b>{name}</b> /reset @shoh_bot"
    assert to_old_latin("çiqim, töladim, göşt") == "chiqim, to'ladim, go'sht"
    assert i18n.get("btn_expense", "uz_latn") == "💸 Çiqim"
    # A keyboard sent before the switch still works
    assert "💸 Chiqim" in BTN_EXPENSE and "💸 Çiqim" in BTN_EXPENSE
    items = parse_natural_transactions("tuşlik 45 ming, çoy 5 ming, 300ming kommunalga töladim", now=NOW)
    assert [(i.tx_type, int(i.amount), i.note) for i in items] == [
        ("expense", 45_000, "tuşlik"),
        ("expense", 5_000, "çoy"),
        ("expense", 300_000, "kommunalga"),
    ]


def test_every_day_plans() -> None:
    book = parse_natural_plan("Men har kuni soat 9da kitob o'qishim kerak", NOW)
    assert book.repeat_daily and book.event_time == "09:00" and book.remind_at == "2027-01-03 09:00"
    wake = parse_natural_plan("har kuni soat 7 da turishim kerak", NOW)
    assert wake.repeat_daily and wake.event_time == "07:00"
    once = parse_natural_plan("ertaga soat 10 da Anvar bilan uchrashuv", NOW)
    assert not once.repeat_daily and once.remind_at == "2027-01-03 09:30"  # 30 minutes before


@pytest.mark.asyncio
async def test_debts_list_daily_plan_and_evening_report(tmp_path: Path) -> None:
    db = Database(tmp_path / "d.db")
    await db.init()
    try:
        uid = 42
        for tx_type, amount, category, note in [
            ("expense", 500_000, "🤝 Qarz berdim", "Sardorga"),
            ("income", 200_000, "🔄 Qarz qaytishi", "Sardordan"),
            ("income", 1_000_000, "🤝 Qarz oldim", "akamdan"),
            ("expense", 50_000, "🚕 Transport / Yo'lkira", "taksi"),
        ]:
            await db.add_transaction(uid, tx_type, amount, category, note, "2027-01-02 12:00:00")

        report, _ = await _build_balance_report(db, uid, "today", NOW.date(), "uz_latn")
        assert "Qarzlar" in report
        assert "Sardor: <b>300 000 söm</b>" in report  # 500k lent - 200k returned
        assert "Akam: <b>1 000 000 söm</b>" in report

        # Daily plan: after ringing it moves to the same time tomorrow, even if ticked off
        plan = await db.add_plan_returning(uid, "2027-01-02", "text", "2027-01-02 08:00:00",
                                           text_content="kitob o'qish", event_time="09:00",
                                           remind_at="2027-01-02 09:00", repeat_daily=True)
        await db.set_plan_done(uid, plan.id, True)
        due = await db.get_due_reminders("2027-01-02 09:00")
        assert [p.id for p in due] == [plan.id]
        await _after_reminder(db, due[0], datetime(2027, 1, 2, 9, 0, 30, tzinfo=TZ))
        moved = await db.get_plan(uid, plan.id)
        assert moved.remind_at == "2027-01-03 09:00" and not moved.reminded and not moved.is_done
        assert [p.id for p in await db.get_plans(uid, plan_date="2027-01-05")] == [plan.id]

        # 21:00: everyone who saved something today gets the day's list, once
        bot = MagicMock()
        bot.send_message = AsyncMock()
        await _maybe_send_daily_digests(bot, db, datetime(2027, 1, 2, 21, 0, tzinfo=TZ))
        await _maybe_send_daily_digests(bot, db, datetime(2027, 1, 2, 21, 5, tzinfo=TZ))
        assert bot.send_message.await_count == 1
        sent = bot.send_message.await_args.kwargs
        assert sent["chat_id"] == uid and "Kunlik hisobot" in sent["text"] and "taksi" in sent["text"]
    finally:
        await db.close()


def test_credit_and_loans_with_return_days() -> None:
    items = parse_natural_transactions(
        "50 million so'm kredit oldim, 100 million so'm oylik oldim, "
        "50 million so'm qarz oldim, 20 kundan keyin qaytarishim kerak",
        now=NOW,
    )
    assert [(i.tx_type, int(i.amount), i.category, i.due_at) for i in items] == [
        ("income", 50_000_000, "🏦 Kredit oldim", None),
        ("income", 100_000_000, "💼 Oylik maosh", None),
        ("income", 50_000_000, "🤝 Qarz oldim", "2027-01-22 10:00"),
    ]
    # Money given "to be returned" is a loan even without the word "qarz"
    for text in ("50 million so'm berdim, 20 kundan keyin qaytarish kerak",
                 "Sardorga 50 mln berdim 20 kundan keyin qaytaradi"):
        (item,) = parse_natural_transactions(text, now=NOW)
        assert (item.tx_type, item.category, item.due_at) == ("expense", "🤝 Qarz berdim", "2027-01-22 10:00")
    assert _short("kreditga 3 mln to'ladim") == [("expense", 3_000_000, "🏦 Kredit to'lovi")]
    assert _short("taksiga 20 ming berdim") == [("expense", 20_000, "🚕 Transport / Yo'lkira")]


def test_excel_has_debts_on_dashboard_and_own_sheet() -> None:
    from io import BytesIO

    from openpyxl import load_workbook

    from bot.db import Transaction, summarize_transactions
    from bot.debts import summarize_debts
    from bot.excel_export import build_finance_excel

    txs = [
        Transaction(1, 42, "expense", 500_000, "🤝 Qarz berdim", "Sardorga", "2027-01-02 10:00:00"),
        Transaction(2, 42, "income", 200_000, "🔄 Qarz qaytishi", "Sardordan", "2027-01-02 11:00:00"),
        Transaction(3, 42, "income", 50_000_000, "🏦 Kredit oldim", "kredit", "2027-01-02 12:00:00"),
        Transaction(4, 42, "expense", 3_000_000, "🏦 Kredit to'lovi", "kreditga", "2027-01-02 13:00:00"),
    ]
    debts = summarize_debts(txs)
    assert debts.lent == [("Sardor", 300_000)] and debts.borrowed == [("Kredit", 47_000_000)]
    wb = load_workbook(BytesIO(build_finance_excel(
        "Jasur", "Bugun", summarize_transactions(txs), txs, [], "uz_latn", debts, txs).getvalue()))
    assert "Qarzlar" in wb.sheetnames
    dashboard = {r[0]: r[1] for r in wb.worksheets[0].iter_rows(min_row=6, max_row=10, values_only=True)}
    assert dashboard["Menga qaytarilişi kerak"] == 300_000
    assert dashboard["Men qaytarişim kerak"] == 47_000_000
    cells = [c for row in wb["Qarzlar"].iter_rows(values_only=True) for c in row if c is not None]
    assert "Sardor" in cells and 300_000 in cells and "Kredit" in cells
