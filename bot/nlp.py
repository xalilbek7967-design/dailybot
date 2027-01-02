from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta

from bot.i18n import to_new_latin, to_old_latin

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
    """Transliterate Uzbek/Russian Cyrillic to lowercase-compatible Latin for matching.

    New-alphabet letters (ş, ç, ğ, ö) become the digraphs the keyword lists use.
    """
    cleaned = _APOS_RE.sub("'", to_old_latin(text))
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
    "milion": 1_000_000, "milyon": 1_000_000, "millon": 1_000_000,
    "milliard": 1_000_000_000, "mlrd": 1_000_000_000,
    "milliarda": 1_000_000_000, "milliardov": 1_000_000_000,
}

_NUM_WORD_SET = (
    set(_ONES) | set(_TENS) | set(_HUNDREDS) | set(_SCALES)
    | {"yuz", "yarim", "poltora", "poltori"}
)

_UNIT_ALT = (
    r"mlrd|milliardov|milliarda|milliard|"
    r"mln|millionov|milliona|million|milion|milyon|millon|"
    r"ming|tisyachu|tisyachi|tisyacha|tisyach|tis|"
    r"k|m|b"
)

_NUMERIC_AMOUNT_RE = re.compile(
    # Optional currency glued to the number/unit ("5000so'm", "50mingsum") is part of the match
    # A case ending is kept too: "200 mingga" / "50 ming so'mga" (= paid for) -> group 3
    rf"(?<!\d)(\d{{1,3}}(?:[\s_]\d{{3}})+(?:[.,]\d+)?|\d+(?:[.,]\d+)*)\s*({_UNIT_ALT})?"
    rf"(?:\s?(?:so'm|som|sum|uzs))?(ga|ka|lik|dan)?(?=\s|$|[,.;!?])",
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
    "milion": 1_000_000,
    "milyon": 1_000_000,
    "millon": 1_000_000,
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
            "havas", "makro", "choy", "kofe", "ichimlik", "cola", "kola", "pepsi", "fanta",
            "kafe", "restoran", "fastfood", "burger", "lavash", "shaurma",
            "pizza", "pitsa", "shirinlik", "tort", "shakar", "yog'", "yog", "suv", "tuxum",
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
            "mashina", "shina", "parkovka", "jarima", "yol", "moshin", "avtomobil", "tuning", "zapchast", "ehtiyot qism",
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
            "zaryadka", "sovg'a", "sovga", "xarid", "magazin", "do'kon", "televizor", "muzlatkich", "konditsioner", "maishiy", "noutbuk", "kompyuter", "mebel", "kirmoshin", "kir yuvish", "xolodilnik", "holodilnik", "changyutgich", "plita",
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
    "otkazdim", "yubordim", "quydim", "quyib oldim", "to'latdim",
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
    "mana", "shu", "narsaga", "narsa", "bugun", "kecha", "quydim",
    "qarz", "qarzga", "qaytaradi", "qaytarib", "beradi", "berishi", "qaytarishi",
    "kerak", "muddat", "muddati", "ertaga", "indin", "keyin", "so'ng", "song",
    "kuni", "kun", "da", "ga", "qaytaraman", "beraman", "dolg", "vernet", "vernyot", "otdast",
    "qarzim", "qarzimni", "qarzini", "qarzni", "qaytardi", "qaytardim", "berdi",
    "qaytarishim", "qaytarish", "qaytarishi", "oldi", "bor", "qoldi", "berishim", "berishi",
    "to'lashim", "to'lashi", "menda", "menga", "mendan", "kreditim",
    "eslat", "eslatib", "eslatgin", "eslating", "men", "meni", "shu", "sumani", "summani", "summasini",
    "to'layman", "tolayman", "har", "oy", "gacha",
    # Russian (transliterated)
    "dohod", "rashod", "prihod", "dengi", "sum", "kupil", "kupila",
    "potratil", "potratila", "oplatil", "oplatila", "zaplatil", "zaplatila",
    "poluchil", "poluchila", "otdal", "otdala", "vzyal", "vzyala",
    "dal", "dala", "segodnya", "vchera", "zavtra", "za", "na", "v", "po",
    "dlya", "ot", "s", "i",
}


@dataclass(frozen=True)
class PaymentReminder:
    """'Oylik to'lov 448 ming, 8-yanvargacha to'lashim kerak, soat 10:00 da eslat': no money moves,
    the user wants to be reminded (every month when they say "har oy")."""

    amount: float
    note: str
    due_at: str  # "YYYY-MM-DD HH:MM"
    monthly: bool


@dataclass(frozen=True)
class ParsedTransactionItem:
    tx_type: str
    amount: float
    category: str
    note: str
    # Debts only: when the money should come back / be paid back ("YYYY-MM-DD HH:MM")
    due_at: str | None = None


DEBT_CATEGORIES = ("🤝 Qarz berdim", "🤝 Qarz oldim", "🏦 Kredit oldim")
_PRONOUNS = frozenset({
    "men", "meni", "mening", "menda", "menga", "mendan", "biz", "bizni", "bizning", "avo", "ham", "u", "uni",
    "ya", "mne", "menya", "i", "my", "me",
})


def debt_person(note: str) -> str:
    """'Sardorga' / 'Sardordan' / 'akamdan' -> 'Sardor' / 'Sardor' / 'Akam': one name per person.

    A word with a "to / from / of" ending wins over the first word ("Meni avo bankdan" -> "Bank").
    """
    words = [w.strip(",.!?;:") for w in (note or "").split()]
    words = [w for w in words if w and w.lower() not in _PRONOUNS]
    if not words:
        return "—"
    suffix = re.compile(r"(?:ning|lardan|larga|dan|ga|ka|qa|ni|da)$", re.I)
    pick = next((w for w in words if len(w) > 4 and suffix.search(w)), words[0])
    name = suffix.sub("", pick) or pick
    return name[:1].upper() + name[1:]


# Every category that moves a debt, for the "who owes whom" list in the balance report
DEBT_ALL_CATEGORIES = DEBT_CATEGORIES + (
    "🔄 Qarz qaytishi", "🔄 Qarzimni qaytardim", "🏦 Kredit to'lovi", "📋 Mening qarzim", "📋 Menga qarzdor",
)

# A sentence about a debt that already exists (no money moves now)
_I_OWE_RE = re.compile(
    r"kreditim|kredit(?:im)?\s+(?:bor|qoldi)|qarzim\b[^,.;]*\b(?:bor|qoldi)|qarzim\s+(?:bor|qoldi)"
    r"|\b(?:kredit|qarz)\w*\s+(?:bor|qoldi)\b|berishim\s+kerak|to'lashim\s+kerak|qaytarishim\s+kerak"
    r"|ya\s+dolzh|u\s+menya\s+(?:kredit|dolg)|i\s+owe"
)
_OWES_ME_RE = re.compile(
    r"qarzi\s+bor|qarzdor|berishi\s+kerak|qaytarishi\s+kerak|to'lashi\s+kerak|dolzh\w*\s+mne|owes\s+me"
)
_MOVED_RE = re.compile(
    r"\b(?:oldim|oldik|berdim|berdik|to'ladim|toladim|tushdi|keldi|qaytardim|qaytardi|qildim|ketdi|"
    r"tashladim|o'tkazdim|otkazdim|vzyal|vzyala|dal|dala|poluchil|vernul|oplatil)\b"
)
_MONTHLY_RE = re.compile(r"\boyiga\b|\bhar\s+oy|ezhemesyach|v\s+mesyats|per\s+month|monthly")


def _existing_debt(words: str) -> str | None:
    """'50 mln kreditim bor' -> '📋 Mening qarzim'; 'Jasur menga 500 ming berishi kerak' -> '📋 Menga qarzdor'."""
    low = cyrillic_to_latin(words).lower()
    if _MOVED_RE.search(low):
        return None
    # "Sardorning mendan qarzi bor" is someone else's debt; "qarzim", "berishim" are mine
    mine = re.search(r"qarzim|kreditim|berishim|to'lashim|qaytarishim|\bmenda\b|ya\s+dolzh|i\s+owe", low)
    if not mine and (_OWES_ME_RE.search(low) or re.search(r"\bmendan\b[^,.;]*\bqarz", low)):
        return "📋 Menga qarzdor"
    if _I_OWE_RE.search(low):
        return "📋 Mening qarzim"
    return None

_CREDIT_RE = re.compile(r"kredit|credit|ipotek|mikroqarz|mikrozaym")
# "... berdim, 20 kundan keyin qaytaradi": lending even without the word "qarz"
_WILL_RETURN_RE = re.compile(r"qaytar(?:adi|ishi|ib beradi|ish kerak|ishadi)|vern[eyo]t|vernut|pay\s*back|return")
_I_WILL_RETURN_RE = re.compile(r"qaytarishim|qaytaraman|qaytarib beraman|qaytarish kerak|vernu\b|verne[mt]|pay\s*back")


def normalize_uzbek_spoken_numbers(text: str) -> str:
    """Convert Uzbek/Russian spoken number sequences (Latin or Cyrillic) into digits."""
    if "\n" in text:  # each line is its own entry: keep the line breaks for splitting
        return "\n".join(normalize_uzbek_spoken_numbers(line) for line in text.split("\n"))
    text = to_old_latin(text)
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


_MLN_WORD = r"(?:mln|million|milion|milyon|millon|m)"
_COMPOUND_RES = (
    # "2 mlrd 300 mln" -> 2 300 000 000
    (re.compile(r"(?<![\d.,])(\d+)\s*(?:mlrd|milliard)\s+(\d{1,3})\s*" + _MLN_WORD + r"\b", re.I),
     lambda m: str(int(m.group(1)) * 1_000_000_000 + int(m.group(2)) * 1_000_000)),
    # "5 milion 581 ming" / "5 mln 581k" -> 5 581 000
    (re.compile(r"(?<![\d.,])(\d+(?:[.,]\d+)?)\s*" + _MLN_WORD + r"\s+(\d{1,3})\s*(?:ming|tis\w*|k)\b", re.I),
     lambda m: str(round(float(m.group(1).replace(",", ".")) * 1_000_000) + int(m.group(2)) * 1_000)),
    # "5 mln 581 000" -> 5 581 000
    (re.compile(r"(?<![\d.,])(\d+)\s*" + _MLN_WORD + r"\s+(\d{1,3}\s?\d{3})(?![\d.,])", re.I),
     lambda m: str(int(m.group(1)) * 1_000_000 + int(m.group(2).replace(" ", "")))),
)


def _merge_compound_amounts(text: str) -> str:
    for rx, repl in _COMPOUND_RES:
        text = rx.sub(repl, text)
    return text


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
    if _CREDIT_RE.search(low):  # a bank loan is kept apart from debts between people
        return "🏦 Kredit oldim" if tx_type == "income" else "🏦 Kredit to'lovi"
    if "qarz" not in low and "dolg" not in low:
        if tx_type == "expense" and _WILL_RETURN_RE.search(low) and "qaytardim" not in low:
            return "🤝 Qarz berdim"
        if tx_type == "income" and _I_WILL_RETURN_RE.search(low):
            return "🤝 Qarz oldim"
    if "qarz" in low or "dolg" in low:
        if tx_type == "income":
            if any(w in low for w in _DEBT_RETURN_WORDS) and "qaytardim" not in low:
                return "🔄 Qarz qaytishi"
            return "🤝 Qarz oldim"
        # Paying back my own debt is not lending: "qarzimni qaytardim", "вернул долг"
        if re.search(r"qarzimni|qarzni qaytardim|qaytardim|vernul|vernula", low):
            return "🔄 Qarzimni qaytardim"
        return "🤝 Qarz berdim"
    # Home appliances first: "kir yuvish mashinasi", "kirmoshin" are not cars
    if tx_type == "expense" and _APPLIANCE_RE.search(low):
        return "🛒 Xaridlar / Kiyim"
    table = INCOME_KEYWORDS if tx_type == "income" else EXPENSE_KEYWORDS
    for category, keywords in table:
        for kw in keywords:
            if len(kw) <= 3:
                if re.search(rf"\b{re.escape(kw)}\b", low):
                    return category
            elif len(kw) <= 4:
                # "shim" (trousers) must not match "to'lashim" / "berishim"
                if re.search(rf"\b{re.escape(kw)}", low):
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
        # "qarz oldim" / "kredit oldim": borrowed money comes in
        if has_person_from or _CREDIT_RE.search(low) or "qarz" in low or "dolg" in low:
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
    without_amt = _PLACEHOLDER_RE.sub(" ", without_amt)
    without_amt = re.sub(r"(?:^|\s)[+-]\s*", " ", without_amt)
    tokens = []
    for tok in without_amt.split():
        bare = tok.lower().strip(",.!?;:")
        if not bare or bare in _NOISE_WORDS or _WEEKDAY_WORD_RE.fullmatch(bare):
            continue
        tokens.append(tok.strip(",.!?;:"))
    note = " ".join(tokens).strip()
    return note[:150]


# ---------- dates inside finance messages ("15-yanvarda qaytaradi", "3 kundan keyin") ----------

_MONTH_ALT = (
    r"yanvar|fevral|mart|aprel|may|iyun|iyul|avgust|sent[ya]?abr|okt[ya]?abr|noyabr|dekabr|"
    r"january|february|march|april|june|july|august|september|october|november|december"
)
_MONTH_NUM: dict[str, int] = {
    "yanvar": 1, "fevral": 2, "mart": 3, "aprel": 4, "may": 5, "iyun": 6, "iyul": 7,
    "avgust": 8, "sent": 9, "okt": 10, "noyabr": 11, "dekabr": 12,
    "january": 1, "february": 2, "march": 3, "april": 4, "june": 6, "july": 7,
    "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
}
_WEEKDAYS: dict[str, int] = {
    "dushanba": 0, "seshanba": 1, "chorshanba": 2, "payshanba": 3, "juma": 4, "shanba": 5, "yakshanba": 6,
    "ponedelnik": 0, "vtornik": 1, "sred": 2, "chetverg": 3, "pyatnits": 4, "subbot": 5, "voskresen": 6,
    "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3, "friday": 4, "saturday": 5, "sunday": 6,
}
_WEEKDAY_WORD_RE = re.compile(rf"(?:{'|'.join(_WEEKDAYS)})(?:ga|da|gacha)?")
_REL_UNIT_RE = (
    r"(?:kun(?:dan|da|ga)?|hafta(?:dan|da|ga)?|oy(?:dan|da|ga)?|yil(?:dan|da|ga)?|"
    r"dn(?:ya|ey)|den|nedel\w*|mesyats\w*|god(?:a)?|let|days?|weeks?|months?)"
)

# Date/time phrases are hidden behind placeholders before amounts are searched, so
# "15-yanvarda", "soat 18 da" or "3 kundan keyin" never become an amount.
_PROTECT_RES: tuple[re.Pattern, ...] = (
    re.compile(r"\b\d{4}-\d{2}-\d{2}\b"),
    re.compile(r"\b\d{1,2}\.\d{1,2}\.\d{2,4}\b"),
    re.compile(r"\b\d{1,2}:\d{2}\b"),
    re.compile(rf"\b\d{{1,2}}\s*-?\s*(?:{_MONTH_ALT})\w*", re.IGNORECASE),
    re.compile(
        rf"\b(?:{_MONTH_ALT})\w*\s+\d{{1,2}}(?:\s*-?\s*(?:sana\w*|chislo\w*|da|ga|gacha))?(?=\s|$|[,.;!?])",
        re.IGNORECASE,
    ),
    re.compile(r"\b\d{1,2}\s*-?\s*(?:sana|chislo)\w*", re.IGNORECASE),
    re.compile(rf"\bcherez\s+(?:\d+\s+)?{_REL_UNIT_RE}", re.IGNORECASE),
    re.compile(r"\bin\s+\d+\s+(?:days?|weeks?|months?)\b", re.IGNORECASE),
    re.compile(
        rf"\b\d+\s*{_REL_UNIT_RE}(?=\s|$|[,.;!?])(?:\s+(?:keyin|so'ng|song|ichida|ichi|later))?",
        re.IGNORECASE,
    ),
    re.compile(r"\bsoat\s+\d{1,2}(?:\s*(?:da|ga|larda|yarim(?:da|ga)?))?\b", re.IGNORECASE),
    re.compile(r"\bv\s+\d{1,2}\s*(?:chas(?:a|ov)?|utr[ao]|vecher[a]?|dnya|noch[iy])\b", re.IGNORECASE),
)
_PLACEHOLDER_RE = re.compile(r"§([a-z]+)§")


def _ph_name(i: int) -> str:
    out = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        out = chr(ord("a") + r) + out
    return out


def _protect_dates(text: str) -> tuple[str, dict[str, str]]:
    phrases: dict[str, str] = {}

    def _sub(m: re.Match) -> str:
        name = _ph_name(len(phrases))
        phrases[name] = m.group(0)
        return f" §{name}§ "

    for rx in _PROTECT_RES:
        text = rx.sub(_sub, text)
    return re.sub(r"[ \t]{2,}", " ", text).strip(), phrases


def _restore_dates(text: str, phrases: dict[str, str]) -> str:
    return _PLACEHOLDER_RE.sub(lambda m: phrases.get(m.group(1), " "), text)


def _adjust_hour(hour: int, low: str, has_leading_zero: bool) -> int:
    """'soat 3 da' means 15:00 in everyday speech unless morning is said explicitly."""
    if any(
        w in low
        for w in ("kechqurun", "kechki", "tushdan keyin", "abeddan keyin", "vecher", "dnya", "dnem",
                  "evening", "afternoon", " pm")
    ):
        if 1 <= hour <= 11:
            hour += 12
    elif any(
        w in low
        for w in ("ertalab", "saharda", "kechasi", "utrom", "utra", "noch", "morning", " am",
                  # waking up is a morning thing: "soat 7 da turishim kerak"
                  "turish", "turaman", "uyg'on", "vstat", "vstayu", "prosnu", "wake")
    ):
        if ("kechasi" in low or "noch" in low) and hour == 12:
            hour = 0
    elif not has_leading_zero and 1 <= hour <= 7:
        hour += 12
    return hour


def _add_months(day: date, n: int) -> date:
    month_index = day.month - 1 + n
    year, month = day.year + month_index // 12, month_index % 12 + 1
    for dd in (day.day, 30, 29, 28):
        try:
            return date(year, month, dd)
        except ValueError:
            continue
    return date(year, month, 28)


def _due_day(low: str, today: date) -> date | None:
    if m := re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", low):
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    if m := re.search(r"\b(\d{1,2})\.(\d{1,2})\.(\d{2,4})\b", low):
        year = int(m.group(3))
        try:
            return date(year + 2000 if year < 100 else year, int(m.group(2)), int(m.group(1)))
        except ValueError:
            return None

    m = re.search(rf"\b(\d{{1,2}})\s*-?\s*({_MONTH_ALT})", low)
    m2 = None if m else re.search(rf"\b({_MONTH_ALT})\w*\s+(\d{{1,2}})\b", low)
    if m or m2:
        dnum = int(m.group(1) if m else m2.group(2))
        mword = m.group(2) if m else m2.group(1)
        month = next(v for k, v in _MONTH_NUM.items() if mword.startswith(k))
        try:
            day = date(today.year, month, dnum)
            return day if day >= today else date(today.year + 1, month, dnum)
        except ValueError:
            return None

    m = re.search(rf"\b(\d+)\s*({_REL_UNIT_RE})(?=\s|$|[,.;!?])", low) or re.search(
        rf"\b(?:cherez|bir)\s+()({_REL_UNIT_RE})(?=\s|$|[,.;!?])", low
    )
    if m:
        n = int(m.group(1) or 1)
        unit = m.group(2)
        if unit.startswith(("kun", "dn", "den", "day")):
            return today + timedelta(days=n)
        if unit.startswith(("hafta", "nedel", "week")):
            return today + timedelta(days=7 * n)
        if unit.startswith(("oy", "mesyats", "month")):
            return _add_months(today, n)
        return _add_months(today, 12 * n)

    if m := re.search(r"\b(\d{1,2})\s*-?\s*(?:sana|chislo)", low):
        # "20-sanada": this month's 20th, or next month's if it has passed
        base = date(today.year, today.month, 1)
        for k in (0, 1):
            month_start = _add_months(base, k)
            try:
                day = month_start.replace(day=int(m.group(1)))
            except ValueError:
                continue
            if day >= today:
                return day
        return None

    if "indin" in low or "poslezavtra" in low or "day after tomorrow" in low:
        return today + timedelta(days=2)
    if "ertaga" in low or "zavtra" in low or "tomorrow" in low:
        return today + timedelta(days=1)
    if "bugun" in low or "segodnya" in low or "today" in low:
        return today
    for word, wd in _WEEKDAYS.items():
        if re.search(rf"\b{word}", low):
            return today + timedelta(days=(wd - today.weekday()) % 7 or 7)
    return None


def parse_due_datetime(text: str, now: datetime, default_hour: int = 10) -> datetime | None:
    """When a debt is due: '15-yanvarda', 'ertaga soat 18 da', '3 kundan keyin', 'juma kuni'.

    A day without a time means 10:00. A date that already passed this year means next year.
    Returns None when the text names no day or time at all.
    """
    low = cyrillic_to_latin(text).lower()
    day = _due_day(low, now.date())
    time_parts = _parse_spoken_hour_phrase(low)
    if day is None and time_parts is None:
        return None
    if time_parts is None:
        hour, minute = default_hour, 0
    else:
        hour, minute, lead_zero = time_parts
        hour = _adjust_hour(hour, low, lead_zero)
    base = day or now.date()
    due = datetime(base.year, base.month, base.day, hour, minute, tzinfo=now.tzinfo)
    if day is None and due <= now:  # only a time was said and it already passed today
        due += timedelta(days=1)
    return due


# ---------- splitting one message into several entries ----------

_COUNT_UNIT_RE = re.compile(
    r"^\s*(?:ta|dona|kg|kilo\w*|gr|gramm?|litr|l|metr|sht|shtuk\w*|pachka|qop|juft)\b",
    re.IGNORECASE,
)
_CURRENCY_RE = re.compile(r"(?:so'm|som|sum|uzs)(?:ga|ka|lik|dan)?$", re.IGNORECASE)

# Finance verbs close an entry: "oylik oldim | 200 ming go'sht oldim | 50 ming benzin quydim"
_ENTRY_END_WORDS = frozenset({
    "oldim", "oldin", "oldik", "berdim", "berdik", "ketdi", "tushdi", "keldi", "to'ladim", "toladim",
    "to'latdim", "quydim", "tashladim", "tashladi", "o'tkazdim", "otkazdim", "yubordim", "ishlatdim",
    "sarfladim", "qildim", "olindi", "berildi", "berdi", "berishdi", "tashlashdi", "qaytardim",
    "qaytardi", "sotdim",
    "potratil", "potratila", "kupil", "kupila", "poluchil", "poluchila", "oplatil", "oplatila",
    "zaplatil", "zaplatila", "otdal", "otdala", "prishlo", "postupilo", "vernul", "vernula", "vernuli",
    "spent", "bought", "received", "paid", "got",
})
_FILLER_WORDS = frozenset({"bugun", "kecha", "va", "ham", "yana", "segodnya", "vchera", "i", "today", "and"})


def _is_count(clause: str, m: re.Match) -> bool:
    """'2 ta non', '1 kg go'sht': a quantity, not money."""
    return not m.group(2) and bool(_COUNT_UNIT_RE.match(clause[m.end():]))


def _is_money_like(m: re.Match) -> bool:
    value = _parse_numeric_token(m.group(1), m.group(2))
    return value is not None and bool(m.group(2) or value >= 1000 or _CURRENCY_RE.search(m.group(0)))


def _has_words(text: str) -> bool:
    for tok in _PLACEHOLDER_RE.sub(" ", text).split():
        bare = tok.lower().strip(",.!?;:+-")
        if bare and bare not in _FILLER_WORDS and re.search(r"[a-z]", bare):
            return True
    return False


def _split_multi_amount_clause(clause: str) -> list[str]:
    """Split 'go'sht 200000 benzin 50000' (no punctuation) into one piece per amount.

    Only amounts that look like money (with a unit or >= 1000) count, so counts
    like '2 ta non 5000' stay together. A finance verb or a +/- sign ends an entry;
    otherwise the words go with the amount on the side the user writes them.
    """
    money = [
        m for m in _NUMERIC_AMOUNT_RE.finditer(clause) if _is_money_like(m) and not _is_count(clause, m)
    ]
    if len(money) < 2:
        return [clause]

    # Words only after the amounts -> "200000 go'sht 50000 benzin" (amount first)
    amount_first = not _has_words(clause[: money[0].start()]) and _has_words(clause[money[-1].end():])
    cuts: list[int] = []
    for prev, nxt in zip(money, money[1:]):
        gap = clause[prev.end(): nxt.start()]
        sign = re.search(r"(?:^|\s)([+-])\s*$", gap)
        if sign:  # "+5mln oylik -200ming benzin"
            cuts.append(prev.end() + sign.start(1))
            continue
        verb_end = None
        for w in re.finditer(r"\S+", gap):
            if w.group(0).lower().strip(",.!?;:") in _ENTRY_END_WORDS:
                verb_end = w.end()
        if verb_end is not None:
            cuts.append(prev.end() + verb_end)
        else:
            cuts.append(nxt.start() if amount_first else prev.end())

    parts, start = [], 0
    for cut in cuts:
        parts.append(clause[start:cut])
        start = cut
    parts.append(clause[start:])
    return [p.strip() for p in parts if p.strip()]


_APPLIANCE_RE = re.compile(
    r"kirmoshin|kir\s*yuvish|xolodilnik|holodilnik|muzlatkich|televizor|maishiy\s*texnika|changyutgich|konditsioner"
)
_MONEY_WORD_RE = re.compile(r"(?:so'm|som|sum|ming|million|milion|mln|mlrd)(?:ga|lik|dan)?[,.!?;:]*", re.I)
_SCALE_WORD_RE = re.compile(r"(?:ming|million|milion|mln|mlrd)", re.I)


def amounts_missing(transcript: str) -> bool:
    """A money word with no number before it: speech-to-text dropped an amount ("tuning qildim so'mga")."""
    tokens = _merge_compound_amounts(normalize_uzbek_spoken_numbers(transcript or "")).split()
    for i, tok in enumerate(tokens):
        if _MONEY_WORD_RE.fullmatch(tok):
            prev = tokens[i - 1] if i else ""
            if not re.search(r"\d", prev) and not _SCALE_WORD_RE.fullmatch(prev.strip(",.!?;:")):
                return True
    return False


def _amount_window(clause: str, m: re.Match, before: int = 3, after: int = 5) -> str:
    """The few words around an amount, up to the verb that closes its entry.

    "500000000 so'mga moshin oldim tuning qildim ..." -> "moshin oldim".
    """
    before_words = _PLACEHOLDER_RE.sub(" ", clause[: m.start()]).split()[-before:]
    after_words: list[str] = []
    for w in _PLACEHOLDER_RE.sub(" ", clause[m.end():]).split():
        after_words.append(w)
        if w.lower().strip(",.!?;:") in _ENTRY_END_WORDS or len(after_words) >= after:
            break
    # Amount first ("X so'mga moshin oldim"): the words after it; otherwise the words before it
    words = after_words if after_words else before_words
    return " ".join(words)


def _type_from_words(text: str) -> str | None:
    """'benzin 200 ming' -> expense, 'oylik 5 mln' -> income, when no verb says it."""
    low = cyrillic_to_latin(text).lower()
    if "qarz" in low or "dolg" in low or _CREDIT_RE.search(low):
        return None
    inc = classify_category("income", low) != "➕ Boshqa kirim"
    exp = classify_category("expense", low) not in ("📌 Boshqa chiqim", "🎉 Dam olish / Boshqa")
    if inc != exp:
        return "income" if inc else "expense"
    return None


def _pick_amount(clause: str, matches: list[re.Match]) -> re.Match | None:
    usable = [
        m for m in matches if not _is_count(clause, m) and _parse_numeric_token(m.group(1), m.group(2))
    ]
    money = [m for m in usable if _is_money_like(m)]
    if money:
        return money[0]
    return usable[0] if usable else None


def parse_natural_transactions(
    raw_text: str,
    forced_tx_type: str | None = None,
    now: datetime | None = None,
    payment_reminders: list[PaymentReminder] | None = None,
) -> list[ParsedTransactionItem]:
    """Parse one or more natural Uzbek income/expense entries from text or STT transcript.

    With `now`, a debt's return day ("15-yanvarda qaytaradi") is kept in `due_at`, and
    payment plans with a day ("8-yanvargacha to'lashim kerak") are added to `payment_reminders`.
    """
    if not raw_text or not raw_text.strip():
        return []

    new_alphabet = bool(re.search(r"[şçğöŞÇĞÖ]", raw_text))
    normalized = _merge_compound_amounts(normalize_uzbek_spoken_numbers(raw_text.strip()))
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

    protected, phrases = _protect_dates(normalized)

    # Split into candidate clauses on commas, newlines, semicolons, or ' va ' / ' i ' / ' potom '
    raw_clauses = re.split(
        r"[,\n;]+|(?<=\d)\.\s+|(?<=[a-z'])\.\s+|\s+\.\s*|\s+(?:va|hamda|keyin|so'ng|song|undan\s+keyin|potom|zatem|takje|takzhe|i)\s+",
        protected,
        flags=re.IGNORECASE,
    )
    clauses: list[str] = []
    for c in raw_clauses:
        if c and c.strip():
            clauses.extend(_split_multi_amount_clause(c.strip()))

    # Global fallback type inferred from full message (e.g. "... chiqim")
    global_type = forced_tx_type or _infer_tx_type(_PLACEHOLDER_RE.sub(" ", protected), fallback_type=None)

    items: list[ParsedTransactionItem] = []
    # A payment plan whose day comes in the next piece: "har oy 448 ming to'layman. 8-yanvargacha ..."
    pending_plan: tuple[float, str, bool] | None = None
    for clause in clauses:
        match = _pick_amount(clause, list(_NUMERIC_AMOUNT_RE.finditer(clause)))
        if match is None:
            if pending_plan and now is not None:
                due = parse_due_datetime(_restore_dates(clause, phrases), now)
                if due:
                    amount_p, note_p, monthly_p = pending_plan
                    if payment_reminders is not None:
                        payment_reminders.append(PaymentReminder(
                            amount=amount_p, note=note_p, due_at=due.strftime("%Y-%m-%d %H:%M"), monthly=monthly_p,
                        ))
                    pending_plan = None
                    continue
            # "..., 15-yanvarda qaytaradi": the return day said apart from the debt itself
            if now is not None and items and not items[-1].due_at:
                rest = _restore_dates(clause, phrases)
                due = parse_due_datetime(rest, now)
                prev = items[-1]
                category = prev.category
                if category not in DEBT_CATEGORIES:
                    # "50 mln berdim, 20 kundan keyin qaytarish kerak": that money was a loan
                    low_rest = cyrillic_to_latin(rest).lower()
                    if due and re.search(r"qaytar|vern|return|pay\s*back", low_rest) and "qaytardim" not in low_rest:
                        category = "🤝 Qarz berdim" if prev.tx_type == "expense" else "🤝 Qarz oldim"
                if due and category in DEBT_CATEGORIES:
                    items[-1] = replace(prev, category=category, due_at=due.strftime("%Y-%m-%d %H:%M"))
            continue
        amount = _parse_numeric_token(match.group(1), match.group(2))
        if amount is None:
            continue
        # Avoid treating small plain dates/counts like "1", "2" without units or finance cues
        if amount < 100 and not match.group(2) and forced_tx_type is None and global_type is None:
            continue

        words = _PLACEHOLDER_RE.sub(" ", clause)
        existing = None if forced_tx_type else _existing_debt(words)
        monthly = bool(_MONTHLY_RE.search(cyrillic_to_latin(words).lower()))
        low_words = cyrillic_to_latin(words).lower()
        asks_reminder = bool(re.search(r"eslat|napomn|remind", low_words))
        # "har oy 448 ming to'layman" / "oylik to'lov": a regular payment, not salary and not spent yet
        pays_regularly = monthly and re.search(r"to'la(?:yman|ymiz|b\s+turaman|shim)|to'lov|tolov|platezh|plach", low_words)
        if (existing and (monthly or asks_reminder)) or pays_regularly:
            # "oyiga 3 mln to'lashim kerak", "... 8-yanvargacha to'lashim kerak, eslat":
            # a payment plan, not a new debt or an expense; remind on its day if one is given
            due = parse_due_datetime(_restore_dates(clause, phrases), now) if now is not None else None
            note = _clean_note(clause, match.span())
            note = to_new_latin(note) if new_alphabet else note
            if due and payment_reminders is not None:
                payment_reminders.append(PaymentReminder(
                    amount=amount, note=note, due_at=due.strftime("%Y-%m-%d %H:%M"), monthly=monthly,
                ))
            elif not due:
                pending_plan = (amount, note, monthly)
            continue
        if existing:
            note = _clean_note(clause, match.span())
            if not note and _CREDIT_RE.search(cyrillic_to_latin(words).lower()):
                note = "kredit"  # one "Kredit" line in the debts list
            if new_alphabet:
                note = to_new_latin(note)
            due = parse_due_datetime(_restore_dates(clause, phrases), now) if now is not None else None
            items.append(
                ParsedTransactionItem(
                    tx_type="expense" if existing == "📋 Mening qarzim" else "income",
                    amount=amount,
                    category=existing,
                    note=note,
                    due_at=due.strftime("%Y-%m-%d %H:%M") if due else None,
                )
            )
            continue
        inferred = _infer_tx_type(words, fallback_type=None)
        if (
            inferred == "income"
            and (match.group(3) or "").lower() in ("ga", "ka")
            and not any(cue in cyrillic_to_latin(words).lower() for cue in _INCOME_CUES)
        ):
            inferred = "expense"
        tx_type = (
            forced_tx_type
            or inferred
            or _type_from_words(words)
            or global_type
            # Default to expense if user wrote "<amount> <thing>" like "50ming taksi"
            or "expense"
        )
        note = _clean_note(clause, match.span())
        # A long spoken sentence with one amount ("500 million so'mga moshin oldim, tuning qildim,
        # uyga oziq-ovqat...") is about the words right next to that amount, not all of it
        window = _amount_window(clause, match) if len(words.split()) > 8 else ""
        window_note = _clean_note(window, (0, 0)) if window else ""
        if window_note:
            note = window_note
        if new_alphabet:  # keep the user's own spelling: "çoy", not "choy"
            note = to_new_latin(note)
        # The note has "qarz" / "qaytaradi" removed as noise, so debts are read from the whole clause
        debtish = re.search(r"qarz|dolg|kredit|credit|ipotek|qaytar|vern", cyrillic_to_latin(words).lower())
        category = classify_category(tx_type, words if debtish else (note or words))
        if window and not debtish and category in ("📌 Boshqa chiqim", "➕ Boshqa kirim"):
            category = classify_category(tx_type, words)
        due_at = None
        if now is not None and category in DEBT_CATEGORIES:
            rest = _restore_dates(clause[: match.start()] + " " + clause[match.end():], phrases)
            due = parse_due_datetime(rest, now)
            due_at = due.strftime("%Y-%m-%d %H:%M") if due else None
        items.append(
            ParsedTransactionItem(
                tx_type=tx_type,
                amount=amount,
                category=category,
                note=note,
                due_at=due_at,
            )
        )

    return items


DEBT_PLAN_CATEGORY = "💰 Qarz eslatmasi"

PLAN_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    (DEBT_PLAN_CATEGORY, ("qarz", "dolg", "debt")),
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
    repeat_daily: bool = False


_DAILY_RE = re.compile(
    r"\bhar\s+kun|\bhar\s+ertalab|\bhar\s+kech|\bkundalik\b|\bkazhd\w*\s+den|\bkajd\w*\s+den|"
    r"\bezhednevn|\bejednevn|\bevery\s*day\b|\bdaily\b"
)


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
    repeat_daily = bool(_DAILY_RE.search(low))
    time_parts = _parse_spoken_hour_phrase(low)
    event_time_str: str | None = None
    remind_at_str: str | None = None
    lead_used = default_lead_minutes

    if time_parts is not None:
        hour, minute, has_leading_zero = time_parts
        hour = _adjust_hour(hour, low, has_leading_zero)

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
        if repeat_daily:
            # "Har kuni soat 9 da kitob o'qish": the reminder rings at that time every day
            remind_at_str = event_dt.strftime("%Y-%m-%d %H:%M")
            lead_used = 0
        elif remind_dt > now:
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
        repeat_daily=repeat_daily and event_time_str is not None,
    )
