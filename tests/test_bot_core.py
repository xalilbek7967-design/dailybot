from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import openpyxl
import pytest

from bot.db import Database
from bot.excel_export import build_finance_excel
from bot.utils import (
    format_money,
    parse_amount,
    parse_quick_transaction,
    parse_reminder_time,
    period_bounds,
)


def test_parse_amount_variants() -> None:
    assert parse_amount("3mln") == 3_000_000
    assert parse_amount("3.5 mln") == 3_500_000
    assert parse_amount("3,5mln") == 3_500_000
    assert parse_amount("50ming") == 50_000
    assert parse_amount("45 ming so'm") == 45_000
    assert parse_amount("2 500 000") == 2_500_000
    assert parse_amount("150000") == 150_000
    assert parse_amount("1.500.000") == 1_500_000
    assert parse_amount("1.2mlrd") == 1_200_000_000
    assert parse_amount("0") is None
    assert parse_amount("-5000") is None
    assert parse_amount("salom") is None


def test_parse_quick_transaction() -> None:
    assert parse_quick_transaction("+ 3mln Oylik maosh") == ("income", 3_000_000, "Oylik maosh")
    assert parse_quick_transaction("-45ming Tushlik") == ("expense", 45_000, "Tushlik")
    assert parse_quick_transaction("- 120000") == ("expense", 120_000, "")
    assert parse_quick_transaction("salom 5000") is None


def test_format_money() -> None:
    assert format_money(3_000_000) == "3 000 000 so'm"
    assert format_money(45_500) == "45 500 so'm"


def test_parse_reminder_time() -> None:
    tz = timezone(timedelta(hours=5))
    now = datetime(2026, 12, 14, 10, 0, tzinfo=tz)

    same_day = parse_reminder_time("14:30", now)
    assert same_day == datetime(2026, 12, 14, 14, 30, tzinfo=tz)

    next_day = parse_reminder_time("08:00", now)
    assert next_day == datetime(2026, 12, 15, 8, 0, tzinfo=tz)

    tomorrow = parse_reminder_time("ertaga 09:15", now)
    assert tomorrow == datetime(2026, 12, 15, 9, 15, tzinfo=tz)

    explicit = parse_reminder_time("2026-12-20 18:45", now)
    assert explicit == datetime(2026, 12, 20, 18, 45, tzinfo=tz)

    assert parse_reminder_time("25:99", now) is None
    assert parse_reminder_time("noto'g'ri", now) is None


@pytest.mark.asyncio
async def test_database_finance_plans_and_excel(tmp_path: Path) -> None:
    db = Database(tmp_path / "test.db")
    await db.init()

    user_id = 1001
    await db.ensure_user(user_id, "Ali Valiyev", "alivali", "2026-12-01 09:00:00")

    # 3 mln income + two expenses
    await db.add_transaction(user_id, "income", 3_000_000, "💼 Oylik maosh", "Dekabr oyligi", "2026-12-01 10:00:00")
    tx_food = await db.add_transaction(user_id, "expense", 120_000, "🍔 Ovqat / Oziq-ovqat", "Bozorlik", "2026-12-02 13:15:00")
    await db.add_transaction(user_id, "expense", 50_000, "🚕 Transport / Yo'lkira", "Taksi", "2026-12-03 18:00:00")

    start_iso, end_iso, label = period_bounds("month", datetime(2026, 12, 14).date())
    summary = await db.get_balance_summary(user_id, start_iso, end_iso)
    assert summary.total_income == 3_000_000
    assert summary.total_expense == 170_000
    assert summary.balance == 2_830_000
    assert summary.expense_by_category[0] == ("🍔 Ovqat / Oziq-ovqat", 120_000)

    # Plans: text + voice with due reminder
    p1 = await db.add_plan(
        user_id=user_id,
        plan_date="2026-12-14",
        kind="text",
        created_at="2026-12-14 08:00:00",
        text_content="Hisobotlarni topshirish",
        remind_at="2026-12-14 09:00",
    )
    p2 = await db.add_plan(
        user_id=user_id,
        plan_date="2026-12-14",
        kind="voice",
        created_at="2026-12-14 08:05:00",
        telegram_file_id="AwACAgIAAxkBAAIBZ123",
        transcript="Soat 15:00 da uchrashuv",
        remind_at="2026-12-14 14:45",
    )

    due = await db.get_due_reminders("2026-12-14 10:00")
    assert [p.id for p in due] == [p1]
    await db.mark_reminded(p1)
    assert await db.get_due_reminders("2026-12-14 10:00") == []

    assert await db.toggle_plan_done(user_id, p1) is True
    plans = await db.get_plans(user_id, plan_date="2026-12-14")
    assert len(plans) == 2

    txs = await db.get_transactions(user_id, start_iso, end_iso)
    excel_io = build_finance_excel("Ali Valiyev", label, summary, txs, plans)
    wb = openpyxl.load_workbook(excel_io, data_only=False)
    assert wb.sheetnames == ["Umumiy hisobot", "Kirim va Chiqimlar", "Kunlik rejalar"]

    ws_sum = wb["Umumiy hisobot"]
    assert ws_sum["B6"].value == 3_000_000
    assert ws_sum["B7"].value == 170_000
    assert ws_sum["B8"].value == 2_830_000

    ws_tx = wb["Kirim va Chiqimlar"]
    assert ws_tx["E2"].value == 3_000_000
    assert ws_tx["E3"].value == -120_000
    assert ws_tx["E5"].value == "=SUM(E2:E4)"

    ws_plans = wb["Kunlik rejalar"]
    assert ws_plans["E2"].value in ("Yozma", "Ovozli xabar")
    assert ws_plans.max_row == 3

    # Delete transaction works cleanly
    assert await db.delete_transaction(user_id, tx_food) is True
    assert await db.delete_plan(user_id, p2) is True
