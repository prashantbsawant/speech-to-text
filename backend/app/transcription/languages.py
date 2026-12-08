"""The 14 languages supported by Cohere Transcribe 2.0, and script-based detection."""

import unicodedata
from collections import Counter

SUPPORTED_LANGUAGES: dict[str, dict[str, str]] = {
    "en": {"name": "English", "native": "English", "dir": "ltr"},
    "ar": {"name": "Arabic", "native": "العربية", "dir": "rtl"},
    "fr": {"name": "French", "native": "Français", "dir": "ltr"},
    "de": {"name": "German", "native": "Deutsch", "dir": "ltr"},
    "es": {"name": "Spanish", "native": "Español", "dir": "ltr"},
    "it": {"name": "Italian", "native": "Italiano", "dir": "ltr"},
    "pt": {"name": "Portuguese", "native": "Português", "dir": "ltr"},
    "nl": {"name": "Dutch", "native": "Nederlands", "dir": "ltr"},
    "pl": {"name": "Polish", "native": "Polski", "dir": "ltr"},
    "el": {"name": "Greek", "native": "Ελληνικά", "dir": "ltr"},
    "zh": {"name": "Chinese (Mandarin)", "native": "中文", "dir": "ltr"},
    "ja": {"name": "Japanese", "native": "日本語", "dir": "ltr"},
    "ko": {"name": "Korean", "native": "한국어", "dir": "ltr"},
    "vi": {"name": "Vietnamese", "native": "Tiếng Việt", "dir": "ltr"},
}

AUTO = "auto"


def normalize_language(value: str | None) -> str | None:
    """Return a supported code, or None for automatic detection. Raises ValueError otherwise."""
    if value is None or value == "" or value.lower() == AUTO:
        return None
    code = value.lower().split("-")[0].split("_")[0]
    if code not in SUPPORTED_LANGUAGES:
        raise ValueError(f"Unsupported language '{value}'.")
    return code


def _script_of(ch: str) -> str | None:
    if not ch.isalpha():
        return None
    name = unicodedata.name(ch, "")
    if name.startswith("ARABIC"):
        return "arabic"
    if name.startswith("GREEK"):
        return "greek"
    if name.startswith("HANGUL"):
        return "hangul"
    if name.startswith(("HIRAGANA", "KATAKANA")):
        return "kana"
    if name.startswith("CJK"):
        return "han"
    if name.startswith("LATIN"):
        return "latin"
    return "other"


def detect_language_from_text(text: str) -> str | None:
    """Best-effort language identification from the writing system of a transcript.

    Cohere Transcribe 2.0 detects the spoken language internally when no language
    is given, but does not return a label. The script tells us the language
    reliably for Arabic, Greek, Korean, Japanese and Chinese. Latin-script
    languages cannot be told apart this way, so we return None for them rather
    than guess.
    """
    counts = Counter(s for s in map(_script_of, text) if s)
    if not counts:
        return None
    if counts["kana"]:
        return "ja"
    script, _ = counts.most_common(1)[0]
    return {"arabic": "ar", "greek": "el", "hangul": "ko", "han": "zh"}.get(script)


def text_direction(text: str) -> str:
    """'rtl' if the first strong directional character is right-to-left, else 'ltr'."""
    for ch in text:
        bidi = unicodedata.bidirectional(ch)
        if bidi in ("R", "AL"):
            return "rtl"
        if bidi == "L":
            return "ltr"
    return "ltr"
