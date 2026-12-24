"""English/Hindi interface translation."""

from __future__ import annotations

from services.rules import translations

SUPPORTED_LANGUAGES = ("en", "hi")


def normalise_lang(lang: str | None) -> str:
    return lang if lang in SUPPORTED_LANGUAGES else "en"


def translate(key: str, lang: str = "en", **kwargs) -> str:
    """Return a translated string, falling back to English then the key."""
    lang = normalise_lang(lang)
    data = translations()
    text = (data.get(lang) or {}).get(key)
    if text is None:
        text = (data.get("en") or {}).get(key, key)
    if kwargs:
        try:
            text = text.format(**kwargs)
        except (KeyError, IndexError, ValueError):
            pass
    return text


def all_keys_missing() -> dict[str, list[str]]:
    """Utility used by the translation check script/tests."""
    data = translations()
    english = set((data.get("en") or {}).keys())
    hindi = set((data.get("hi") or {}).keys())
    return {"missing_hi": sorted(english - hindi), "missing_en": sorted(hindi - english)}
