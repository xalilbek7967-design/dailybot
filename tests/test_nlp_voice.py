from __future__ import annotations

from bot.nlp import parse_natural_transactions


def _simple(text: str) -> list[tuple[str, float, str]]:
    return [(t.tx_type, t.amount, t.category) for t in parse_natural_transactions(text)]


def test_debts_stay_in_income_expense() -> None:
    assert _simple("Sardordan besh yuz ming qarz oldim") == [("income", 500000.0, "🤝 Qarz oldim")]
    assert _simple("Jasurga uch yuz ming qarz berdim") == [("expense", 300000.0, "🤝 Qarz berdim")]
    assert _simple("Anvarga qarzimni qaytardim yuz ming") == [("expense", 100000.0, "🔄 Qarzimni qaytardim")]
    assert _simple("Akam qarzini qaytardi ikki yuz ming") == [("income", 200000.0, "🔄 Qarz qaytishi")]


def test_several_amounts_in_one_sentence() -> None:
    expected = [
        ("expense", 200000.0, "🍔 Ovqat / Oziq-ovqat"),
        ("expense", 50000.0, "🚕 Transport / Yo'lkira"),
    ]
    assert _simple("bozordan go'sht oldim ikki yuz ming, keyin benzinga ellik ming") == expected
    assert _simple("bozordan go'sht oldim ikki yuz ming keyin benzinga ellik ming") == expected
    assert len(_simple("go'sht 200000 benzin 50000 non 5000")) == 3
    assert _simple("2 ta non 8000") == [("expense", 8000.0, "🍔 Ovqat / Oziq-ovqat")]


def test_gemini_debt_due_is_validated() -> None:
    from datetime import datetime

    from bot.config import resolve_timezone
    from bot.voice import parse_gemini_answer

    now = datetime(2027, 1, 2, 20, 0, tzinfo=resolve_timezone("Asia/Tashkent"))
    answer = {
        "transcript": "Sardorga 500 ming qarz berdim, 15-yanvarda qaytaradi, taksiga 20 ming",
        "kind": "finance",
        "items": [
            {"type": "expense", "amount": 500000, "category": "🤝 Qarz berdim", "note": "Sardor", "due": "2027-01-15 10:00"},
            # A due on a non-debt item and a due in the past are both ignored
            {"type": "expense", "amount": 20000, "category": "🚕 Transport / Yo'lkira", "note": "taksi", "due": "2027-01-15 10:00"},
            {"type": "expense", "amount": 1000, "category": "🤝 Qarz berdim", "note": "x", "due": "2026-12-01 10:00"},
        ],
    }
    items = parse_gemini_answer(answer, now=now).items
    assert [i.due_at for i in items] == ["2027-01-15 10:00", None, None]
