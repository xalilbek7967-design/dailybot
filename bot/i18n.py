from __future__ import annotations
import json
from pathlib import Path

DEFAULT_LANG = "uz_latn"

SUPPORTED_LANGUAGES: dict[str, str] = {
    "uz_latn": "🇺🇿 Oʻzbekcha (Lotin)",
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

def adapt_script_to_user_lang(text: str, user_lang: str) -> str:
    if not text:
        return ""
    if user_lang == "uz_latn":
        return cyr_to_lat(text)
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
        """The text of `key` in every language (to match reply-keyboard buttons)."""
        return frozenset(self.get(key, lang) for lang in SUPPORTED_LANGUAGES)

    def category(self, name: str, lang: str = DEFAULT_LANG) -> str:
        """Categories are stored in Uzbek Latin; show them in the user's language.

        Custom categories typed by the user have no translation and are shown as is.
        """
        return self.locales.get(normalize_lang(lang), {}).get(f"cat:{name}", name)

i18n = I18nManager()

def t(key: str, lang: str = DEFAULT_LANG, **kwargs) -> str:
    return i18n.get(key, lang, **kwargs)
