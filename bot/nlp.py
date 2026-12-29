from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta

# Uzbek/Russian Cyrillic -> Latin transliteration for script-independent parsing
_CYR_MAP: dict[str, str] = {
    "а": "a", "б": "b", "в": "v", "г": "g", "ғ": "g'", "д": "d",
    "е": "e", "ё": "yo", "ж": "j", "з": "z", "и": "i", "й": "y",
    "к": "k", "қ": "q", "л": "l", "м": "m", "н": "n", "о": "o",
    "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ў": "o'",
    "ф": "f", "х": "x", "ҳ": "h", "ц": "ts", "ч": "ch", "ш": "sh",
    "щ": "sh", "ъ": "'", "ы": "i", "ь": "", "э": "e", "ю": "yu",
    "я": "ya",
}
_CYR_TRANS = str.maketrans(_CYR_MAP)
_CYR_RE = re.compile(r"[а-яёўқғҳ]", re.IGNORECASE)
_APOS_RE = re.compile(r"[’‘ʼʻ`]")


def has_cyrillic(text: str) -> bool:
    return bool(_CYR_RE.search(text))


def cyrillic_to_latin(text: str) -> str:
    """Transliterate Uzbek/Russian Cyrillic to lowercase-compatible Latin for matching."""
    cleaned = _APOS_RE.sub("'", text)
    if not _CYR_RE.search(cleaned):
        return cleaned
    out: list[str] = []
    for ch in cleaned:
        low = ch.lower()
        rep = _CYR_MAP.get(low)
        if rep is None:
            out.append(ch)
        else:
            out.append(rep)
    return "".join(out)


# Uzbek + Russian spoken number words -> numeric values
_ONES: dict[str, int] = {
    "nol": 0, "nol'": 0,
    "bir": 1, "odin": 1, "odna": 1, "odno": 1,
    "ikki": 2, "dva": 2, "dve": 2,
    "uch": 3, "tri": 3,
    "to'rt": 4, "tort": 4, "chetire": 4, "chetyre": 4,
    "besh": 5, "pyat": 5,
    "olti": 6, "shest": 6,
    "yetti": 7, "sem": 7,
    "sakkiz": 8, "vosem": 8,
    "to'qqiz": 9, "toqqiz": 9, "devyat": 9,
}

_TENS: dict[str, int] = {
    "o'n": 10, "on": 10, "desyat": 10,
    "odinnadtsat": 11, "dvenadtsat": 12, "trinadtsat": 13,
    "chetirnadtsat": 14, "pyatnadtsat": 15, "shestnadtsat": 16,
    "semnadtsat": 17, "vosemnadtsat": 18, "devyatnadtsat": 19,
    "yigirma": 20, "dvadtsat": 20,
    "o'ttiz": 30, "ottiz": 30, "tridtsat": 30,
    "qirq": 40, "sorok": 40,
    "ellik": 50, "pyatdesyat": 50,
    "oltmish": 60, "shestdesyat": 60,
    "yetmish": 70, "semdesyat": 70,
    "sakson": 80, "vosemdesyat": 80,
    "to'qson": 90, "toqson": 90, "devyanosto": 90,
}

_HUNDREDS: dict[str, int] = {
    "sto": 100, "dvesti": 200, "trista": 300, "chetiresta": 400,
    "pyatsot": 500, "shestsot": 600, "semsot": 700, "vosemsot": 800,
    "devyatsot": 900,
}

_SCALES: dict[str, int] = {
    "ming": 1_000, "tis": 1_000, "tisyach": 1_000, "tisyachi": 1_000,
    "tisyacha": 1_000, "tisyachu": 1_000,
    "million": 1_000_000, "mln": 1_000_000, "milliona": 1_000_000, "millionov": 1_000_000,
    "milliard": 1_000_000_000, "mlrd": 1_000_000_000,
    "milliarda": 1_000_000_000, "milliardov": 1_000_000_000,
}

_NUM_WORD_SET = (
    set(_ONES) | set(_TENS) | set(_HUNDREDS) | set(_SCALES)
    | {"yuz", "yarim", "poltora", "poltori"}
)

_UNIT_ALT = (
    r"mlrd|milliardov|milliarda|milliard|"
    r"mln|millionov|milliona|million|"
    r"ming|tisyachu|tisyachi|tisyacha|tisyach|tis|"
    r"k|m|b"
)

_NUMERIC_AMOUNT_RE = re.compile(
    # Optional currency glued to the number/unit ("5000so'm", "50mingsum") is part of the match
    rf"(?<!\d)(\d{{1,3}}(?:[\s_]\d{{3}})+(?:[.,]\d+)?|\d+(?:[.,]\d+)*)\s*({_UNIT_ALT})?(?:so'm|som|sum|uzs)?(?=\s|$|[,.;!?])",
    re.IGNORECASE,
)

_UNIT_MULT: dict[str, float] = {
    "mlrd": 1_000_000_000,
    "milliard": 1_000_000_000,
    "milliarda": 1_000_000_000,
    "milliardov": 1_000_000_000,
    "b": 1_000_000_000,
    "mln": 1_000_000,
    "million": 1_000_000,
    "milliona": 1_000_000,
    "millionov": 1_000_000,
    "m": 1_000_000,
    "ming": 1_000,
    "tis": 1_000,
    "tisyach": 1_000,
    "tisyachi": 1_000,
    "tisyacha": 1_000,
    "tisyachu": 1_000,
    "k": 1_000,
}

EXPENSE_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    (
        "🍔 Ovqat / Oziq-ovqat",
        (
            "ovqat", "oziq", "tushlik", "kechki", "nonushta", "obed", "uzhin",
            "osh", "palov", "shashlik", "somsa", "lag'mon", "lagmon", "non",
            "go'sht", "gosht", "tovuq", "baliq", "sut", "qatiq", "meva",
            "sabzavot", "kartoshka", "piyoz", "bozor", "supermarket", "korzinka",
            "havas", "makro", "choy", "kofe", "ichimlik", "cola", "pepsi",
            "kafe", "restoran", "fastfood", "burger", "lavash", "shaurma",
            "pizza", "pitsa", "shirinlik", "tort", "shakar", "yog'", "yog", "suv",
            # Russian (transliterated)
            "produkty", "produkt", "pitanie", "zavtrak", "ujin", "hleb", "myas",
            "kurits", "riba", "molok", "frukt", "ovosh", "rynok", "rynka", "chai",
            "napit", "shashlik", "pelmen", "sahar", "eda",
            # English
            "food", "lunch", "dinner", "breakfast", "bread", "grocer", "coffee", "restaurant", "meal",
        ),
    ),
    (
        "🚕 Transport / Yo'lkira",
        (
            "taksi", "taxi", "yandex", "uklon", "yo'lkira", "yolkira", "yo'l",
            "avtobus", "metro", "marshrutka", "poyezd", "samolyot", "chipta",
            "bilet", "benzin", "metan", "propan", "zapravka", "moyka", "avto",
            "mashina", "shina", "parkovka", "jarima", "yol",
            # Russian (transliterated)
            "doroga", "proezd", "poezd", "samolet", "toplivo", "mashin", "shtraf",
            "zaprav", "moika", "parkov",
            # English
            "bus", "fuel", "petrol", "parking", "uber", "ticket",
        ),
    ),
    (
        "🏠 Uy-joy / Kommunal",
        (
            "kvartira", "ijara", "arenda", "kommunal", "svet", "elektr", "tok",
            "isitish", "chiqindi", "musor", "domofon", "mebel", "ta'mir",
            "tamir", "uy-joy", "uyga", "gazga", "suvga",
            # Russian (transliterated)
            "kvartir", "arend", "otoplen", "remont", "gaz", "za vodu",
            # English
            "rent", "utilit", "electricity", "furniture",
        ),
    ),
    (
        "🛒 Xaridlar / Kiyim",
        (
            "kiyim", "oyoq", "krossovka", "tufli", "shim", "ko'ylak", "koylak",
            "kurtka", "kepka", "sumka", "uzum", "olx", "texnika", "naushnik",
            "zaryadka", "sovg'a", "sovga", "xarid", "magazin", "do'kon",
            "dokon", "kosmetika", "parfyum", "atir", "soat",
            # Russian (transliterated)
            "odejd", "odezhd", "obuv", "krossovk", "bryuk", "rubashk", "tehnik",
            "pokupk", "kosmetik", "duhi", "vesh",
            # English
            "clothes", "shoes", "shopping", "jacket",
        ),
    ),
    (
        "💊 Sog'liq / Dori",
        (
            "dori", "dorixona", "apteka", "shifokor", "doktor", "vrach",
            "kasalxona", "klinika", "analiz", "tish", "stomatolog", "ukol",
            "vitamin", "davolanish", "sog'liq", "sogliq",
            # Russian (transliterated)
            "lekarstv", "aptek", "bolnits", "klinik", "zub", "zdorov", "lechen",
            "tablet", "preparat",
            # English
            "medicine", "pharmacy", "hospital", "dentist",
        ),
    ),
    (
        "📱 Aloqa / Internet",
        (
            "internet", "wifi", "wi-fi", "paynet", "beeline", "ucell",
            "uzmobile", "mobiuz", "humans", "tarif", "megabayt", "aloqa",
            "obuna", "telegram", "telefon", "balans",
            # Russian (transliterated)
            "svyaz", "mobil", "podpisk", "simk",
            # English
            "phone", "subscription",
        ),
    ),
    (
        "🎓 Ta'lim / Kurslar",
        (
            "kurs", "o'qish", "oqish", "dars", "repetitor", "universitet",
            "institut", "maktab", "bog'cha", "bogcha", "kitob", "daftar",
            "ruchka", "kontrakt", "imtihon", "sertifikat", "trening", "ta'lim",
            "talim",
            # Russian (transliterated)
            "ucheb", "uchit", "shkol", "sadik", "detsad", "knig", "tetrad",
            "ekzamen", "urok", "zanyat",
            # English
            "course", "lesson", "school", "tuition", "book",
        ),
    ),
    (
        "🎉 Dam olish / Boshqa",
        (
            "kino", "teatr", "park", "o'yin", "oyin", "dam", "sayohat",
            "futbol", "billiard", "bouling", "boshqa",
            # Russian (transliterated)
            "otdih", "otdyh", "razvlech", "puteshestv", "bilyard",
        ),
    ),
]

INCOME_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ("💼 Oylik maosh", ("oylik", "maosh", "ish haqi", "ishhaqi", "avans", "zarplata", "zarplat", "oklad", "stipendi", "salary", "wage", "paycheck")),
    ("💻 Qo'shimcha daromad", ("frilans", "freelance", "zakaz", "buyurtma", "loyiha", "proyekt", "proekt", "xizmat", "uslug", "qo'shimcha", "qoshimcha")),
    ("📈 Biznes / Savdo", ("savdo", "sotdim", "sotuv", "foyda", "biznes", "tushum", "mijoz", "klient", "kassa", "prodaj", "prodazh", "vyruchk", "viruchk", "pribyl", "pribil")),
    ("🎁 Bonus / Sovg'a", ("bonus", "mukofot", "premiya", "prem", "sovg'a", "sovga", "to'yona", "toyona", "hayitlik", "podarok", "podaril", "nagrada")),
    ("🔄 Qarz qaytishi", ("qaytardi", "qaytarib", "qaytdi", "vernuli")),
]

# Debts are not a separate section: they stay as income ("qarz oldim") or
# expense ("qarz berdim"), just under their own category.
_DEBT_RETURN_WORDS = ("qaytardi", "qaytarib", "qaytdi", "vernuli", "otdal mne", "otdala mne")

_INCOME_CUES = (
    "kirim", "tushdi", "keldi", "oylik", "maosh", "avans", "daromad",
    "bonus", "premiya", "mukofot", "sotdim", "foyda", "qaytardi",
    "qaytarib", "qaytdi", "berishdi", "o'tkazishdi", "otkazishdi",
    "tashladi", "tashlashdi",
    # Russian (transliterated)
    "dohod", "prihod", "poluchil", "poluchila", "postupil", "prishlo",
    "zarplat", "zarabot", "prodal", "prodala", "vernuli", "pereveli",
    "skinuli", "podarili", "vyruchk", "viruchk", "pribyl", "pribil",
    "vzyal v dolg", "vzyala v dolg",
    # English
    "income", "salary", "received", "got paid", "earned",
)

_EXPENSE_CUES = (
    "chiqim", "ketdi", "berdim", "berdik", "qaytardim", "ishlatdim", "sarfladim",
    "to'ladim", "toladim", "xarajat", "rasxod", "sotib oldim",
    "sotib oldin", "xarid qildim", "tashladim", "o'tkazdim",
    "otkazdim", "yubordim",
    # Russian (transliterated)
    "rashod", "potratil", "potratila", "kupil", "kupila", "pokupk",
    "oplatil", "oplatila", "zaplatil", "zaplatila", "otdal", "otdala",
    "dal v dolg", "dala v dolg", "vernul dolg", "vernula dolg",
    "perevel", "perevela", "skinul", "skinula", "zakazal", "zakazala",
    # English
    "spent", "bought", "expense",
)

_NOISE_WORDS = {
    "kirim", "chiqim", "pul", "so'm", "som", "uzs", "oldim", "oldin",
    "berdim", "ketdi", "tushdi", "keldi", "ishlatdim", "sarfladim",
    "to'ladim", "toladim", "xarajat", "qildim", "sotib", "olindi",
    "berildi", "bo'ldi", "boldi", "uchun", "bilan", "va", "ham", "deb",
    "mana", "shu", "narsaga", "narsa", "bugun", "kecha",
    # Russian (transliterated)
    "dohod", "rashod", "prihod", "dengi", "sum", "kupil", "kupila",
    "potratil", "potratila", "oplatil", "oplatila", "zaplatil", "zaplatila",
    "poluchil", "poluchila", "otdal", "otdala", "vzyal", "vzyala",
    "dal", "dala", "segodnya", "vchera", "zavtra", "za", "na", "v", "po",
    "dlya", "ot", "s", "i",
}


@dataclass(frozen=True)
class ParsedTransactionItem:
    tx_type: str
    amount: float
    category: str
    note: str


def normalize_uzbek_spoken_numbers(text: str) -> str:
    """Convert Uzbek/Russian spoken number sequences (Latin or Cyrillic) into digits."""
    work = cyrillic_to_latin(text) if has_cyrillic(text) else text
    tokens = work.split()
    out: list[str] = []
    i = 0

    while i < len(tokens):
        raw_tok = tokens[i]
        low = raw_tok.lower().strip(",.!?;:")
        if low not in _NUM_WORD_SET:
            out.append(raw_tok)
            i += 1
            continue

        # If a scale word (like 'ming', 'mln', 'million', 'тыс') directly follows a digit token
        # such as '10 ming' or '3.5 mln', keep it as the unit for that digit!
        prev_is_digit = bool(out and re.search(r"\d$", out[-1]))
        if prev_is_digit and low in _SCALES:
            out.append(raw_tok)
            i += 1
            continue

        # Collect consecutive number-word tokens
        j = i
        group: list[str] = []
        while j < len(tokens):
            cand = tokens[j].lower().strip(",.!?;:")
            if cand in _NUM_WORD_SET:
                group.append(cand)
                j += 1
            else:
                break

        # Must contain at least one concrete number or meaningful scale to convert
        if group == ["yarim"] or (len(group) == 1 and group[0] in {"mln", "mlrd"}):
            out.append(raw_tok)
            i += 1
            continue

        # Support '3 yarim mln' -> merge leading digit token with yarim + scale
        base_prefix = 0.0
        if prev_is_digit and group[0] == "yarim":
            try:
                base_prefix = float(out[-1].replace(",", "."))
                out.pop()
            except ValueError:
                base_prefix = 0.0

        total = 0.0
        current = base_prefix
        for w in group:
            if w in _ONES:
                current += _ONES[w]
            elif w in _TENS:
                current += _TENS[w]
            elif w in _HUNDREDS:
                current += _HUNDREDS[w]
            elif w == "yuz":
                current = (current if current > 0 else 1) * 100
            elif w == "yarim":
                current += 0.5
            elif w in ("poltora", "poltori"):
                current += 1.5
            elif w in _SCALES:
                scale = _SCALES[w]
                total += (current if current > 0 else 1) * scale
                current = 0.0
        value = total + current
        if value > 0:
            formatted = str(int(round(value))) if abs(value - round(value)) < 1e-6 else str(value)
            # Keep punctuation from the LAST number word ("ikki yuz ming," -> "200000,")
            last_tok = tokens[j - 1]
            trailing = last_tok[len(last_tok.rstrip(",.!?;:")) :]
            out.append(formatted + trailing)
            i = j
        else:
            out.append(raw_tok)
            i = j if j > i + 1 else i + 1

    return " ".join(out)


def _parse_numeric_token(num_part: str, unit: str | None) -> float | None:
    cleaned = re.sub(r"[\s_]+", "", num_part)
    if "." in cleaned and "," in cleaned:
        cleaned = cleaned.replace(",", "")
    elif cleaned.count(".") > 1:
        cleaned = cleaned.replace(".", "")
    elif cleaned.count(",") > 1:
        cleaned = cleaned.replace(",", "")
    elif "," in cleaned:
        left, right = cleaned.split(",", 1)
        cleaned = (left + right) if (len(right) == 3 and not unit) else f"{left}.{right}"
    elif "." in cleaned:
        left, right = cleaned.split(".", 1)
        if len(right) == 3 and not unit and len(left) >= 1 and left != "0":
            cleaned = left + right

    try:
        val = float(cleaned)
    except ValueError:
        return None
    if unit:
        val *= _UNIT_MULT[unit.lower()]
    if val <= 0:
        return None
    return round(val, 2)


def classify_category(tx_type: str, text: str) -> str:
    """Infer the best matching category from Uzbek (Latin/Cyrillic) or Russian text."""
    low = cyrillic_to_latin(text).lower()
    if "qarz" in low or "dolg" in low:
        if tx_type == "income":
            if any(w in low for w in _DEBT_RETURN_WORDS) and "qaytardim" not in low:
                return "🔄 Qarz qaytishi"
            return "🤝 Qarz oldim"
        return "🤝 Qarz berdim"
    table = INCOME_KEYWORDS if tx_type == "income" else EXPENSE_KEYWORDS
    for category, keywords in table:
        for kw in keywords:
            if len(kw) <= 3:
                if re.search(rf"\b{re.escape(kw)}\b", low):
                    return category
            elif kw in low:
                return category
    return "➕ Boshqa kirim" if tx_type == "income" else "📌 Boshqa chiqim"


_SHOP_FROM_WORDS = (
    "bozordan", "do'kondan", "dokondan", "magazindan", "supermarketdan",
    "aptekadan", "dorixonadan", "korzinkadan", "uzumdan", "olxdan",
)


def _infer_tx_type(clause: str, fallback_type: str | None = None) -> str | None:
    stripped = clause.strip()
    if stripped.startswith("+"):
        return "income"
    if stripped.startswith("-"):
        return "expense"

    low = cyrillic_to_latin(stripped).lower()
    words = [w.strip(",.!?;:") for w in low.split()]
    has_person_from = any(
        len(w) > 4 and w.endswith("dan") and w not in _SHOP_FROM_WORDS
        for w in words
    )
    has_to_suffix = any(len(w) > 3 and w.endswith(("ga", "ka", "qa")) for w in words)

    # 0. Explicit debt phrases first (avoid generic 'dal'/'otdal' shadowing 'vernuli dolg')
    if "vzyal v dolg" in low or "vzyala v dolg" in low:
        return "income"
    if "vernuli dolg" in low or "otdal mne dolg" in low or "otdala mne dolg" in low:
        return "income"
    if "dal v dolg" in low or "dala v dolg" in low or "vernul dolg" in low or "vernula dolg" in low:
        return "expense"

    # 1. Explicit expense verbs/cues first (including "berdim", "sotib oldim", "купил")
    for cue in _EXPENSE_CUES:
        if cue in low:
            return "expense"
    if re.search(r"\bdal[a]?\b", low):
        return "expense"
    # 2. Explicit income verbs/cues
    for cue in _INCOME_CUES:
        if cue in low:
            return "income"
    # 3. "oldim" (or STT-misheard "oldin"):
    #    - from a person/source (-dan, not a store) -> ALWAYS income
    #    - shopping/expense items ('bozordan go'sht oldim', 'non oldim') -> expense
    #    - otherwise ('3mln oldim', 'pul oldim') -> income
    if re.search(r"\boldi[mn]\b", low):
        if has_person_from:
            return "income"
        expense_cat = classify_category("expense", low)
        if expense_cat not in ("🎉 Dam olish / Boshqa", "📌 Boshqa chiqim"):
            return "expense"
        return "income"

    # 4. Uzbek case suffixes when verb is omitted:
    #    - '-dan' (ablative from person, e.g. 'akamdan', 'mirjaloldan') -> income
    #    - '-ga/-ka/-qa' (dative, e.g. 'jo'rabekka', 'taksiga') -> expense
    if has_person_from and not has_to_suffix:
        return "income"
    if has_to_suffix and not has_person_from:
        return "expense"

    return fallback_type


def _clean_note(clause: str, amount_span: tuple[int, int]) -> str:
    without_amt = (clause[: amount_span[0]] + " " + clause[amount_span[1] :]).strip()
    without_amt = re.sub(r"^[+-]\s*", "", without_amt)
    tokens = []
    for tok in without_amt.split():
        bare = tok.lower().strip(",.!?;:")
        if bare in _NOISE_WORDS:
            continue
        tokens.append(tok.strip(",.!?;:"))
    note = " ".join(tokens).strip()
    return note[:150]


def _split_multi_amount_clause(clause: str) -> list[str]:
    """Split 'go'sht 200000 benzin 50000' (no punctuation) into one piece per amount.

    Only amounts that look like money (with a unit or >= 1000) count, so counts
    like '2 ta non 5000' stay together.
    """
    money = [
        m
        for m in _NUMERIC_AMOUNT_RE.finditer(clause)
        if (v := _parse_numeric_token(m.group(1), m.group(2))) is not None
        and (m.group(2) or v >= 1000)
    ]
    if len(money) < 2:
        return [clause]

    parts: list[str] = []
    if not clause[: money[0].start()].strip():
        # Amount comes first: "200000 go'sht 50000 benzin"
        for i, m in enumerate(money):
            end = money[i + 1].start() if i + 1 < len(money) else len(clause)
            parts.append(clause[m.start() : end])
    else:
        # Amount comes last: "go'sht 200000 benzin 50000"
        start = 0
        for i, m in enumerate(money):
            end = m.end() if i + 1 < len(money) else len(clause)
            parts.append(clause[start:end])
            start = m.end()
    return [p.strip() for p in parts if p.strip()]


def parse_natural_transactions(
    raw_text: str,
    forced_tx_type: str | None = None,
) -> list[ParsedTransactionItem]:
    """Parse one or more natural Uzbek income/expense entries from text or STT transcript."""
    if not raw_text or not raw_text.strip():
        return []

    normalized = normalize_uzbek_spoken_numbers(raw_text.strip())
    # Ignore obvious time/date tokens like '14:30', 'soat 15 da', '20.12.2026', 'в 15:00'
    if forced_tx_type is None:
        has_money_cue = any(
            w in normalized.lower()
            for w in (
                "mln", "million", "ming", "mlrd", "so'm", "som", "sum",
                "tis", "tisyach", "kirim", "chiqim", "oldim", "berdim",
                "ketdi", "ishlatdim", "sarfladim", "to'ladim", "toladim", "tushdi",
                "dohod", "rashod", "prihod", "kupil", "kupila", "potratil",
                "oplatil", "zaplatil", "zarplat", "dolg", "qarz",
            )
        )
        if not has_money_cue and (
            re.search(
                r"\b(?:soat\s+\d{1,2}|v\s+\d{1,2}(?::\d{2}|\s+chas)|\d{1,2}:\d{2}|\d{1,2}\.\d{1,2}\.\d{4}|\d{4}-\d{2}-\d{2})\b",
                normalized,
                re.IGNORECASE,
            )
        ):
            return []

    # Strip explicit time/date expressions before scanning money numbers
    cleaned_for_money = re.sub(r"\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}\.\d{1,2}\.\d{4}\b|\b\d{1,2}:\d{2}\b", " ", normalized)
    cleaned_for_money = re.sub(
        r"\bsoat\s+\d{1,2}(?:\s*(?:da|ga|larda|yarim(?:da|ga)?))?\b",
        " ",
        cleaned_for_money,
        flags=re.IGNORECASE,
    )
    cleaned_for_money = re.sub(
        r"\bv\s+\d{1,2}\s*(?:chas(?:a|ov)?|utr[ao]|vecher[a]?|dnya|noch[iy])\b",
        " ",
        cleaned_for_money,
        flags=re.IGNORECASE,
    )

    # Split into candidate clauses on commas, newlines, semicolons, or ' va ' / ' i ' / ' potom '
    raw_clauses = re.split(
        r"[,\n;]+|(?<=\d)\.\s+|\s+(?:va|hamda|keyin|so'ng|song|undan\s+keyin|potom|zatem|takje|takzhe|i)\s+",
        cleaned_for_money,
        flags=re.IGNORECASE,
    )
    clauses: list[str] = []
    for c in raw_clauses:
        if c.strip():
            clauses.extend(_split_multi_amount_clause(c.strip()))

    # Global fallback type inferred from full message (e.g. "... chiqim")
    global_type = forced_tx_type or _infer_tx_type(cleaned_for_money, fallback_type=None)

    items: list[ParsedTransactionItem] = []
    for clause in clauses:
        matches = list(_NUMERIC_AMOUNT_RE.finditer(clause))
        if not matches:
            continue

        # Take the valid monetary match in this clause
        for match in matches:
            amount = _parse_numeric_token(match.group(1), match.group(2))
            if amount is None:
                continue
            # Avoid treating small plain dates/counts like "1", "2" without units or finance cues
            if amount < 100 and not match.group(2) and forced_tx_type is None and global_type is None:
                continue

            tx_type = forced_tx_type or _infer_tx_type(clause, fallback_type=global_type)
            if tx_type is None:
                # Default to expense if user wrote "<amount> <thing>" like "50ming taksi"
                tx_type = "expense"

            note = _clean_note(clause, match.span())
            category = classify_category(tx_type, note or clause)
            items.append(
                ParsedTransactionItem(
                    tx_type=tx_type,
                    amount=amount,
                    category=category,
                    note=note,
                )
            )
            break

    return items


PLAN_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    (
        "🏥 Sog'liq / Shifokor",
        (
            "shifokor", "doktor", "vrach", "klinika", "kasalxona", "tish",
            "stomatolog", "analiz", "dorixona", "apteka", "ko'rik", "korik",
            # Russian (transliterated)
            "klinik", "bolnits", "zub", "aptek", "osmotr",
            # English
            "doctor", "dentist", "hospital", "pharmacy",
        ),
    ),
    (
        "🎓 Ta'lim / O'qish",
        (
            "dars", "kurs", "o'qish", "oqish", "universitet", "institut",
            "maktab", "imtihon", "repetitor", "kitob", "trening", "seminar",
            # Russian (transliterated)
            "urok", "ucheb", "zanyat", "shkol", "ekzamen", "knig",
            # English
            "lesson", "class", "exam", "school", "study", "course",
        ),
    ),
    (
        "🤝 Uchrashuv",
        (
            "ko'rish", "korish", "uchrash", "mijoz", "klient", "suhbat",
            "muzokara", "majlis", "yig'ilish", "yigil", "mehmon", "bilan",
            # Russian (transliterated)
            "vstrech", "uvid", "sobesedov", "peregovor", "sobran", "soveshan", "gost",
            # English
            "meeting", "meet ", "interview", "appointment",
        ),
    ),
    (
        "🚗 Safar / Yo'l",
        (
            "aeroport", "vokzal", "poyezd", "samolyot", "safar", "komandirovka",
            "servis", "moyka", "yo'l", "yol",
            # Russian (transliterated)
            "poezd", "samolet", "poezdk", "komandirovk", "moika",
            # English
            "airport", "flight", "trip", "train",
        ),
    ),
    (
        "🛒 Xarid / Bozor",
        (
            "bozor", "do'kon", "dokon", "xarid", "supermarket", "korzinka",
            "sotib", "zakaz",
            # Russian (transliterated)
            "rynok", "magazin", "pokupk", "kupit",
            # English
            "shopping", "groceries", "market", "buy ",
        ),
    ),
    (
        "🏃 Sport / Dam olish",
        (
            "sport", "zal", "trenirovka", "futbol", "suzish", "yugurish",
            "kino", "teatr", "kafe", "to'y", "toy", "restoran",
            # Russian (transliterated)
            "trenirov", "bassein", "basseyn", "svadb",
            # English
            "gym", "workout", "football", "cinema", "movie", "wedding",
        ),
    ),
    (
        "💼 Ish / Vazifa",
        (
            "ofis", "ishxona", "ishda", "ishga", "ishim", "loyiha", "proyekt",
            "hisobot", "topshir", "hujjat", "shartnoma", "bank", "soliq",
            "kompaniya", "zoom", "qo'ng'iroq", "qongiroq", "vazifa",
            # Russian (transliterated)
            "rabot", "proekt", "otchet", "dokument", "dogovor", "nalog",
            "kompan", "zvonok", "pozvon", "zadach", "sdat",
            # English
            "office", "work", "report", "deadline", "contract",
        ),
    ),
]


@dataclass(frozen=True)
class ParsedPlan:
    plan_date: str
    category: str
    event_time: str | None
    remind_at: str | None
    lead_minutes: int


def classify_plan_category(text: str) -> str:
    """Automatically classify a daily plan into an Uzbek category (Latin, Cyrillic, or Russian)."""
    low = cyrillic_to_latin(text).lower()
    for category, keywords in PLAN_KEYWORDS:
        for kw in keywords:
            if kw in low:
                return category
    if re.search(r"\bish\b", low):
        return "💼 Ish / Vazifa"
    return "📌 Shaxsiy / Boshqa"


def _parse_spoken_hour_phrase(low: str) -> tuple[int, int, bool] | None:
    """Extract (hour, minute, has_leading_zero) from Uzbek/Russian time expressions."""
    # 1. Explicit HH:MM or soat HH.MM
    m = re.search(r"\b(\d{1,2}):(\d{2})\b", low)
    if m:
        h_str, min_str = m.group(1), m.group(2)
        h, mn = int(h_str), int(min_str)
        if 0 <= h <= 23 and 0 <= mn <= 59:
            return h, mn, len(h_str) == 2 and h_str.startswith("0")

    m_dot = re.search(r"\b(?:soat|v)\s+(\d{1,2})\.(\d{2})\b", low)
    if m_dot:
        h_str, min_str = m_dot.group(1), m_dot.group(2)
        h, mn = int(h_str), int(min_str)
        if 0 <= h <= 23 and 0 <= mn <= 59:
            return h, mn, len(h_str) == 2 and h_str.startswith("0")

    # 2. 'soat 15 da', '15:00', 'soat 4 yarimda', 'v 15 chasov', 'v 10'
    m_soat = re.search(r"\bsoat\s+(\d{1,2})(?:\s+(yarim))?(?:da|ga|larda)?\b", low)
    if m_soat:
        h_str = m_soat.group(1)
        h = int(h_str)
        mn = 30 if m_soat.group(2) else 0
        if 0 <= h <= 23:
            return h, mn, len(h_str) == 2 and h_str.startswith("0")

    m_ru = re.search(
        r"\b(?:v|at)\s+(\d{1,2})(?:\s*(?:chas(?:a|ov)?|utr[ao]|vecher[a]?|dnya|noch[iy]|pm|am))?(?=\s|$|[,.;!?])",
        low,
    )
    if m_ru:
        h_str = m_ru.group(1)
        h = int(h_str)
        if 0 <= h <= 23:
            return h, 0, len(h_str) == 2 and h_str.startswith("0")

    # 3. '15 da', '10ga' without 'soat' when followed by 'da'/'ga'
    m_bare = re.search(r"\b(\d{1,2})\s*(?:da|ga)\b", low)
    if m_bare:
        h_str = m_bare.group(1)
        h = int(m_bare.group(1))
        if 0 <= h <= 23:
            return h, 0, len(h_str) == 2 and h_str.startswith("0")

    # 4. Spoken Uzbek/Russian words after 'soat' or 'v': 'soat uchda', 'v tri chasa'
    m_word = re.search(
        r"\b(?:soat|v)\s+([a-z']+(?:\s+[a-z']+)?)\b",
        low,
    )
    if m_word:
        raw_words = m_word.group(1).split()
        has_yarim = False
        val = 0
        matched = False
        for idx_w, w in enumerate(raw_words):
            clean_w = re.sub(r"(?:larda|da|ga)$", "", w)
            if clean_w == "yarim":
                has_yarim = True
            elif clean_w in _TENS:
                val += _TENS[clean_w]
                matched = True
            elif clean_w in _ONES:
                val += _ONES[clean_w]
                matched = True
            elif idx_w == 1:
                break
        if matched and not has_yarim:
            tail = low[m_word.end() :].lstrip()
            if re.match(r"^yarim(?:da|ga)?\b", tail):
                has_yarim = True
        if matched and 0 <= val <= 23:
            return val, (30 if has_yarim else 0), False

    return None


def parse_natural_plan(
    raw_text: str,
    now: datetime,
    default_lead_minutes: int = 30,
) -> ParsedPlan:
    """Parse date, event time, auto-category, and 30-min-before reminder (Uzbek Latin/Cyrillic & Russian)."""
    low = cyrillic_to_latin(raw_text).lower()
    target_date: date = now.date()
    explicit_date = False

    # 1. Explicit date
    m_iso = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", low)
    m_dmy = re.search(r"\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b", low)
    if m_iso:
        try:
            target_date = date(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3)))
            explicit_date = True
        except ValueError:
            pass
    elif m_dmy:
        try:
            target_date = date(int(m_dmy.group(3)), int(m_dmy.group(2)), int(m_dmy.group(1)))
            explicit_date = True
        except ValueError:
            pass
    elif "indin" in low or "poslezavtra" in low or "day after tomorrow" in low:
        target_date = (now + timedelta(days=2)).date()
        explicit_date = True
    elif "ertaga" in low or "zavtra" in low or "tomorrow" in low:
        target_date = (now + timedelta(days=1)).date()
        explicit_date = True
    elif "bugun" in low or "segodnya" in low or "today" in low:
        target_date = now.date()
        explicit_date = True

    # 2. Time extraction + smart 24h inference
    time_parts = _parse_spoken_hour_phrase(low)
    event_time_str: str | None = None
    remind_at_str: str | None = None
    lead_used = default_lead_minutes

    if time_parts is not None:
        hour, minute, has_leading_zero = time_parts
        if any(
            w in low
            for w in ("kechqurun", "kechki", "tushdan keyin", "abeddan keyin", "vecher", "dnya", "dnem",
                      "evening", "afternoon", " pm")
        ):
            if 1 <= hour <= 11:
                hour += 12
        elif any(w in low for w in ("ertalab", "saharda", "kechasi", "utrom", "utra", "noch", "morning", " am")):
            if ("kechasi" in low or "noch" in low) and hour == 12:
                hour = 0
        elif not has_leading_zero and 1 <= hour <= 7:
            # In everyday scheduling, 'soat 3 da' / 'в 5' means 15:00 / 17:00
            hour += 12

        event_dt = datetime(
            target_date.year,
            target_date.month,
            target_date.day,
            hour,
            minute,
            tzinfo=now.tzinfo,
        )
        if not explicit_date and event_dt <= now:
            event_dt += timedelta(days=1)
            target_date = event_dt.date()

        event_time_str = event_dt.strftime("%H:%M")

        remind_dt = event_dt - timedelta(minutes=default_lead_minutes)
        if remind_dt > now:
            remind_at_str = remind_dt.strftime("%Y-%m-%d %H:%M")
            lead_used = default_lead_minutes
        elif event_dt > now:
            # Event is less than 30 min away: remind 5 min before (or 1 min from now)
            fallback_dt = max(now + timedelta(minutes=1), event_dt - timedelta(minutes=5))
            if fallback_dt > event_dt:
                fallback_dt = event_dt
            remind_at_str = fallback_dt.strftime("%Y-%m-%d %H:%M")
            lead_used = max(0, int((event_dt - fallback_dt).total_seconds() // 60))

    category = classify_plan_category(raw_text)
    return ParsedPlan(
        plan_date=target_date.isoformat(),
        category=category,
        event_time=event_time_str,
        remind_at=remind_at_str,
        lead_minutes=lead_used,
    )
