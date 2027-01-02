"""Several entries in one message, quantities/dates that are not amounts, and debt return days."""
from __future__ import annotations

from datetime import datetime

import pytest

from bot.config import resolve_timezone
from bot.nlp import parse_due_datetime, parse_natural_transactions

TZ = resolve_timezone("Asia/Tashkent")
NOW = datetime(2027, 1, 2, 20, 0, tzinfo=TZ)  # Saturday evening


def _short(text: str) -> list[tuple[str, int, str]]:
    return [(i.tx_type, int(i.amount), i.category) for i in parse_natural_transactions(text, now=NOW)]


@pytest.mark.parametrize(
    "text, expected",
    [
        (
            "bugun 3 mln oylik oldim 200 ming go'sht oldim 50 ming benzin quydim",
            [
                ("income", 3_000_000, "💼 Oylik maosh"),
                ("expense", 200_000, "🍔 Ovqat / Oziq-ovqat"),
                ("expense", 50_000, "🚕 Transport / Yo'lkira"),
            ],
        ),
        (
            "oylik 5000000 so'm, benzin 200000 so'm, ovqat 150000 so'm",
            [
                ("income", 5_000_000, "💼 Oylik maosh"),
                ("expense", 200_000, "🚕 Transport / Yo'lkira"),
                ("expense", 150_000, "🍔 Ovqat / Oziq-ovqat"),
            ],
        ),
        (
            "+5mln oylik -200ming benzin",
            [("income", 5_000_000, "💼 Oylik maosh"), ("expense", 200_000, "🚕 Transport / Yo'lkira")],
        ),
        (
            "bozordan 2 ta non 10000, 1 kg go'sht 120 ming oldim",
            [("expense", 10_000, "🍔 Ovqat / Oziq-ovqat"), ("expense", 120_000, "🍔 Ovqat / Oziq-ovqat")],
        ),
        (
            "do'stimdan 200 ming qarz oldim 100 ming telefonga tashladim",
            [("income", 200_000, "🤝 Qarz oldim"), ("expense", 100_000, "📱 Aloqa / Internet")],
        ),
        (
            "получил зарплату 5 млн, потратил на продукты 300 тыс, такси 50 тыс",
            [
                ("income", 5_000_000, "💼 Oylik maosh"),
                ("expense", 300_000, "🍔 Ovqat / Oziq-ovqat"),
                ("expense", 50_000, "🚕 Transport / Yo'lkira"),
            ],
        ),
        ("300 ming ovqatga 100 ming taksiga", [
            ("expense", 300_000, "🍔 Ovqat / Oziq-ovqat"),
            ("expense", 100_000, "🚕 Transport / Yo'lkira"),
        ]),
    ],
)
def test_several_entries_in_one_message(text: str, expected: list[tuple[str, int, str]]) -> None:
    assert _short(text) == expected


@pytest.mark.parametrize(
    "text, due",
    [
        ("Sardorga 500 ming qarz berdim, 15-yanvarda qaytaradi", "2027-01-15 10:00"),
        ("15 yanvargacha Sardorga 500 ming qarz berdim", "2027-01-15 10:00"),
        ("Jasurga 300 ming qarz berdim ertaga soat 18 da qaytaradi", "2027-01-03 18:00"),
        ("Alisherga 1 mln qarz berdim 3 kundan keyin beradi", "2027-01-05 10:00"),
        ("akamga 2 mln qarz berdim bir haftadan keyin qaytaradi", "2027-01-09 10:00"),
        ("Jasurga 200 ming qarz berdim juma kuni soat 5 da", "2027-01-08 17:00"),
        ("дал в долг Саше 100 тыс, вернет через 3 дня", "2027-01-05 10:00"),
        ("Bekzoddan 1 mln qarz oldim 20-sanada qaytaraman", "2027-01-20 10:00"),
        ("Sardorga 400 ming qarz berdim 10.02.2027 da", "2027-02-10 10:00"),
    ],
)
def test_debt_return_day_is_understood(text: str, due: str) -> None:
    items = parse_natural_transactions(text, now=NOW)
    assert len(items) == 1, items
    assert items[0].category in ("🤝 Qarz berdim", "🤝 Qarz oldim")
    assert items[0].due_at == due
    # The date is never mistaken for the amount
    assert items[0].amount >= 100_000


def test_debt_without_day_and_non_debt_have_no_due() -> None:
    assert parse_natural_transactions("Sardorga 500 ming qarz berdim", now=NOW)[0].due_at is None
    assert parse_natural_transactions("ertaga 50 ming taksi", now=NOW)[0].due_at is None


def test_parse_due_datetime_rolls_past_dates_forward() -> None:
    assert parse_due_datetime("1-yanvarda", NOW) == datetime(2028, 1, 1, 10, 0, tzinfo=TZ)
    assert parse_due_datetime("soat 9 da ertalab", NOW) == datetime(2027, 1, 3, 9, 0, tzinfo=TZ)
    assert parse_due_datetime("hech qachon", NOW) is None
