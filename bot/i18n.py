from __future__ import annotations
import json
from pathlib import Path

SUPPORTED_LANGUAGES: dict[str, str] = {
    "uz_latn": "🇺🇿 Oʻzbekcha (Lotin)",
    "uz_cyrl": "🇺🇿 Ўзбекча (Кирилл)",
    "ru": "🇷🇺 Русский",
    "en": "🇬🇧 English",
}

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

class I18nManager:
    def __init__(self, locales_dir: Path | str = "locales") -> None:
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

    def get(self, key: str, lang: str = "uz_latn", **kwargs) -> str:
        texts = self.locales.get(lang, self.locales.get("uz_latn", {}))
        text = texts.get(key, key)
        return text.format(**kwargs) if kwargs else text

i18n = I18nManager()
