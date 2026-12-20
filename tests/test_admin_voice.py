from __future__ import annotations

from pathlib import Path

import pytest

from bot.config import parse_admin_ids
from bot.db import Database
from bot.voice import parse_gemini_answer


def test_parse_admin_ids() -> None:
    assert parse_admin_ids("123, 456;789 , abc,") == frozenset({123, 456, 789})
    assert parse_admin_ids("") == frozenset()


def test_gemini_answer_is_validated() -> None:
    r = parse_gemini_answer(
        {
            "transcript": "Go'sht oldim 200000, benzinga 50000, Sardordan 300000 qarz oldim",
            "kind": "finance",
            "items": [
                {"type": "expense", "amount": 200000, "category": "🍔 Ovqat / Oziq-ovqat", "note": "go'sht"},
                # wrong-side category -> re-classified by rules
                {"type": "expense", "amount": 50000, "category": "💼 Oylik maosh", "note": "benzin"},
                {"type": "income", "amount": 300000, "category": "🤝 Qarz oldim", "note": "Sardor qarz"},
                {"type": "expense", "amount": 0, "category": "🍔 Ovqat / Oziq-ovqat", "note": "bad"},
                {"type": "gift", "amount": 10, "category": "x", "note": "bad"},
            ],
        }
    )
    assert r is not None and r.kind == "finance"
    assert [(i.tx_type, i.amount, i.category) for i in r.items] == [
        ("expense", 200000.0, "🍔 Ovqat / Oziq-ovqat"),
        ("expense", 50000.0, "🚕 Transport / Yo'lkira"),
        ("income", 300000.0, "🤝 Qarz oldim"),
    ]


def test_gemini_plan_and_forced_type() -> None:
    plan = parse_gemini_answer(
        {"transcript": "Ertaga soat 3 da Anvar bilan uchrashuv", "kind": "plan", "items": [],
         "plan_category": "🤝 Uchrashuv"}
    )
    assert plan is not None and plan.kind == "plan" and plan.plan_category == "🤝 Uchrashuv"

    forced = parse_gemini_answer(
        {"transcript": "50 ming", "kind": "finance",
         "items": [{"type": "expense", "amount": 50000, "category": "🎉 Dam olish / Boshqa", "note": ""}]},
        forced_tx_type="income",
    )
    assert forced is not None and forced.items[0].tx_type == "income"
    assert forced.items[0].category == "➕ Boshqa kirim"

    assert parse_gemini_answer({"transcript": "", "items": []}) is None


@pytest.mark.asyncio
async def test_user_stats(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db")
    await db.init()
    try:
        await db.ensure_user(1, "Ali", "ali", "2026-12-01 10:00:00")
        await db.ensure_user(2, "Vali", "", "2026-12-20 09:00:00")
        await db.ensure_user(3, "G'ani", "gani", "2026-12-21 08:00:00")
        await db.add_transaction(user_id=1, tx_type="expense", amount=5000, category="x", note="", created_at="2026-12-20 12:00:00")
        stats = await db.get_user_stats("2026-12-21", "2026-12-15")
        assert stats["total"] == 3
        assert stats["new_today"] == 1
        assert stats["new_week"] == 2
        assert stats["active_week"] == 1
        assert stats["transactions"] == 1
        assert sorted(await db.get_all_user_ids()) == [1, 2, 3]
        assert await db.get_user_brief(2) == ("Vali", "")
    finally:
        await db.close()
