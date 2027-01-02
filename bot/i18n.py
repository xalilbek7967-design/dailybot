from __future__ import annotations
import json
import re
from pathlib import Path

DEFAULT_LANG = "uz_latn"

SUPPORTED_LANGUAGES: dict[str, str] = {
    "uz_latn": "🇺🇿 Özbekça (Lotin)",
    "uz_cyrl": "🇺🇿 Ўзбекча (Кирилл)",
    "ru": "🇷🇺 Русский",
    "en": "🇬🇧 English",
}

# Next to the bot package, so it works whatever the current working directory is
_LOCALES_DIR = Path(__file__).resolve().parent.parent / "locales"

_CYR_MAP: dict[str, str] = {
    "а": "a", "б": "b", "в": "v", "г": "g", "ғ": "g'", "д": "d", "е": "e",
    "ё": "yo", "ж": "j", "з": "z", "и": "i", "й": "y", "к": "k", "қ": "q",
    "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r", "с": "s",
    "т": "t", "у": "u", "ў": "o'", "ф": "f", "х": "x", "ҳ": "h", "ц": "ts",
    "ч": "ch", "ш": "sh", "щ": "sh", "ъ": "'", "ы": "i", "ь": "", "э": "e",
    "ю": "yu", "я": "ya",
}

def cyr_to_lat(text: str) -> str:
    res = []
    for ch in text:
        rep = _CYR_MAP.get(ch.lower())
        if rep is None:
            res.append(ch)
        elif ch.isupper():
            # Keep capital letters of names: "Анвар" -> "Anvar", "Шахло" -> "Shahlo"
            res.append(rep[:1].upper() + rep[1:])
        else:
            res.append(rep)
    return "".join(res)

# New Uzbek Latin alphabet (law ÖRQ-1184, in force from 22.04.2027):
# oʻ -> ö, gʻ -> ğ, sh -> ş, ch -> ç, and the separating apostrophe is written ʼ.
_APOSTROPHES = "'’‘ʻ`"
_NEW_LATIN_PAIRS = (
    ("Oʻ", "Ö"), ("oʻ", "ö"), ("Gʻ", "Ğ"), ("gʻ", "ğ"),
    ("SH", "Ş"), ("Sh", "Ş"), ("sh", "ş"), ("CH", "Ç"), ("Ch", "Ç"), ("ch", "ç"),
)
# Markup, placeholders, commands, links and @names are never respelled
_KEEP_RE = re.compile(r"<[^>]*>|\{[^}]*\}|/[A-Za-z_]+|https?://\S+|@\w+")
_OLD_LATIN_TRANS = str.maketrans({
    "ö": "o'", "Ö": "O'", "ğ": "g'", "Ğ": "G'", "ş": "sh", "Ş": "Sh", "ç": "ch", "Ç": "Ch", "ʼ": "'",
})


def _respell(part: str) -> str:
    part = re.sub(rf"([OoGg])[{_APOSTROPHES}]", r"\1ʻ", part)
    for old, new in _NEW_LATIN_PAIRS:
        part = part.replace(old, new)
    # What is left between two letters is the tutuq belgisi: ta'lim -> taʼlim
    return re.sub(rf"(?<=[^\W\d_])[{_APOSTROPHES}](?=[^\W\d_])", "ʼ", part)


def to_new_latin(text: str) -> str:
    """Uzbek Latin text in the new alphabet: 'O'zbekcha, choy, shahar' -> 'Özbekça, çoy, şahar'."""
    out, pos = [], 0
    for m in _KEEP_RE.finditer(text):
        out.append(_respell(text[pos:m.start()]))
        out.append(m.group(0))
        pos = m.end()
    out.append(_respell(text[pos:]))
    return "".join(out)


def to_old_latin(text: str) -> str:
    """Back to the letters the parser knows: 'çiqim 50 ming, tölov' -> "chiqim 50 ming, to'lov"."""
    return text.translate(_OLD_LATIN_TRANS)


def adapt_script_to_user_lang(text: str, user_lang: str) -> str:
    if not text:
        return ""
    if user_lang == "uz_latn":
        return to_new_latin(cyr_to_lat(text))
    return text

def normalize_lang(lang: str | None) -> str:
    return lang if lang in SUPPORTED_LANGUAGES else DEFAULT_LANG

class I18nManager:
    def __init__(self, locales_dir: Path | str = _LOCALES_DIR) -> None:
        self.locales_dir = Path(locales_dir)
        self.locales: dict[str, dict[str, str]] = {}
        self.reload()

    def reload(self) -> None:
        for lang_code in SUPPORTED_LANGUAGES:
            p = self.locales_dir / f"{lang_code}.json"
            if p.exists():
                with open(p, "r", encoding="utf-8") as f:
                    self.locales[lang_code] = json.load(f)
            else:
                self.locales[lang_code] = {}

    def get(self, key: str, lang: str = DEFAULT_LANG, **kwargs) -> str:
        texts = self.locales.get(normalize_lang(lang), {})
        text = texts.get(key)
        if text is None:  # missing translation -> Uzbek Latin -> the key itself
            text = self.locales.get(DEFAULT_LANG, {}).get(key, key)
        return text.format(**kwargs) if kwargs else text

    def variants(self, key: str) -> frozenset[str]:
        """The text of `key` in every language (to match reply-keyboard buttons).

        Old-alphabet spellings of the Uzbek Latin text stay valid, so a keyboard sent
        before the switch to the new alphabet ("💸 Chiqim") still works.
        """
        texts = {self.get(key, lang) for lang in SUPPORTED_LANGUAGES}
        old = to_old_latin(self.get(key, DEFAULT_LANG))
        texts |= {old, old.replace("'", "ʻ")}
        return frozenset(texts)

    def category(self, name: str, lang: str = DEFAULT_LANG) -> str:
        """Categories are stored in Uzbek Latin; show them in the user's language.

        Custom categories typed by the user have no translation and are shown as is.
        """
        return self.locales.get(normalize_lang(lang), {}).get(f"cat:{name}", name)

i18n = I18nManager()

def t(key: str, lang: str = DEFAULT_LANG, **kwargs) -> str:
    return i18n.get(key, lang, **kwargs)
