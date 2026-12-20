from __future__ import annotations

from datetime import datetime, timedelta, timezone

from bot.nlp import (
    classify_category,
    normalize_uzbek_spoken_numbers,
    parse_natural_plan,
    parse_natural_transactions,
)


def test_normalize_uzbek_spoken_numbers() -> None:
    assert normalize_uzbek_spoken_numbers("uch million oylik oldim") == "3000000 oylik oldim"
    assert normalize_uzbek_spoken_numbers("ellik ming taksiga chiqim") == "50000 taksiga chiqim"
    assert normalize_uzbek_spoken_numbers("bir yuz yigirma ming bozorlik") == "120000 bozorlik"
    assert normalize_uzbek_spoken_numbers("10 ming taxi") == "10 ming taxi"
    assert normalize_uzbek_spoken_numbers("3 yarim mln oylik") == "3500000 oylik"


def test_digit_with_space_unit_regression() -> None:
    items = parse_natural_transactions("10 ming taxi")
    assert len(items) == 1
    assert items[0].tx_type == "expense"
    assert items[0].amount == 10_000
    assert items[0].category == "🚕 Transport / Yo'lkira"
    assert items[0].note == "taxi"

    spaced = parse_natural_transactions("2 500 000 oylik kirim")
    assert len(spaced) == 1
    assert spaced[0].tx_type == "income"
    assert spaced[0].amount == 2_500_000


def test_auto_categorize_and_parse_single_and_multi() -> None:
    # Income without clicking category
    inc = parse_natural_transactions("3mln oylik kirim")
    assert len(inc) == 1
    assert inc[0].tx_type == "income"
    assert inc[0].amount == 3_000_000
    assert inc[0].category == "💼 Oylik maosh"

    # Expense without clicking category
    exp = parse_natural_transactions("50ming taksiga chiqim")
    assert len(exp) == 1
    assert exp[0].tx_type == "expense"
    assert exp[0].amount == 50_000
    assert exp[0].category == "🚕 Transport / Yo'lkira"

    # Multi-item expense from natural text / voice transcript
    multi = parse_natural_transactions("120ming bozordan go'sht oldim, 45ming dorixonaga ketdi")
    assert len(multi) == 2
    assert multi[0].tx_type == "expense"
    assert multi[0].amount == 120_000
    assert multi[0].category == "🍔 Ovqat / Oziq-ovqat"
    assert multi[1].tx_type == "expense"
    assert multi[1].amount == 45_000
    assert multi[1].category == "💊 Sog'liq / Dori"


def test_spoken_voice_transcript_to_transactions() -> None:
    transcript = "uch million oylik tushdi va ellik ming taksiga berdim"
    items = parse_natural_transactions(transcript)
    assert len(items) == 2
    assert items[0].tx_type == "income"
    assert items[0].amount == 3_000_000
    assert items[0].category == "💼 Oylik maosh"
    assert items[1].tx_type == "expense"
    assert items[1].amount == 50_000
    assert items[1].category == "🚕 Transport / Yo'lkira"


def test_non_finance_plan_not_mistaken_for_money() -> None:
    assert parse_natural_transactions("bugun soat 14:30 da uchrashuv bor") == []
    assert parse_natural_transactions("ertaga soat 10 da Anvar bilan ko'rishishim kerak") == []
    assert classify_category("expense", "internet uchun to'lov") == "📱 Aloqa / Internet"


def test_parse_natural_plan_today_tomorrow_30min_and_category() -> None:
    tz = timezone(timedelta(hours=5))
    now = datetime(2026, 12, 14, 9, 30, tzinfo=tz)

    # Today at 15:00 -> remind 30 min earlier (14:30) + office category
    p_today = parse_natural_plan("Bugun soat 15:00 da ofisda bo'lishim kerak", now)
    assert p_today.plan_date == "2026-12-14"
    assert p_today.event_time == "15:00"
    assert p_today.remind_at == "2026-12-14 14:30"
    assert p_today.category == "💼 Ish / Vazifa"

    # Tomorrow at 10:00 -> tomorrow date, 09:30 reminder, meeting category
    p_tomorrow = parse_natural_plan("Ertaga soat 10 da Anvar bilan ko'rishishim kerak", now)
    assert p_tomorrow.plan_date == "2026-12-15"
    assert p_tomorrow.event_time == "10:00"
    assert p_tomorrow.remind_at == "2026-12-15 09:30"
    assert p_tomorrow.category == "🤝 Uchrashuv"

    # Spoken Uzbek afternoon time ('soat uchda' -> 15:00 -> remind 14:30)
    p_spoken = parse_natural_plan("soat uchda shifokor ko'rigiga borish", now)
    assert p_spoken.plan_date == "2026-12-14"
    assert p_spoken.event_time == "15:00"
    assert p_spoken.remind_at == "2026-12-14 14:30"
    assert p_spoken.category == "🏥 Sog'liq / Shifokor"


def test_kirim_chiqim_dan_vs_ga_and_oldin_stt() -> None:
    # From-person (-dan) + STT-misheard 'oldin' MUST be income, never expense!
    for phrase, expected_amt, expected_note in [
        ("mirjaloldan 3 million oldin", 3_000_000, "mirjaloldan"),
        ("musulmondan 2.5 million oldin", 2_500_000, "musulmondan"),
        ("akamdan 3 million oldin", 3_000_000, "akamdan"),
        ("akamdan 500ming", 500_000, "akamdan"),
    ]:
        items = parse_natural_transactions(phrase)
        assert len(items) == 1
        assert items[0].tx_type == "income", f"Expected income for {phrase}"
        assert items[0].amount == expected_amt
        assert items[0].note == expected_note

    # Person -dan + 'oldim' stays income even if reason mentions expense word
    from_person_reason = parse_natural_transactions("akamdan 500ming mashina uchun oldim")
    assert len(from_person_reason) == 1
    assert from_person_reason[0].tx_type == "income"
    assert from_person_reason[0].amount == 500_000

    # 'berdim' is always expense
    gave = parse_natural_transactions("mirjalolga 500ming berdim")
    assert len(gave) == 1
    assert gave[0].tx_type == "expense"
    assert gave[0].amount == 500_000

    # To-person (-ka/-ga) MUST be expense!
    exp = parse_natural_transactions("jo'rabekka 2 million")
    assert len(exp) == 1
    assert exp[0].tx_type == "expense"
    assert exp[0].amount == 2_000_000
    assert exp[0].note == "jo'rabekka"

    # Shopping at market ('bozordan ... oldim') MUST stay expense!
    shop = parse_natural_transactions("bozordan 120ming go'sht oldim")
    assert len(shop) == 1
    assert shop[0].tx_type == "expense"
    assert shop[0].category == "🍔 Ovqat / Oziq-ovqat"
