"""Compare values supplied by different documents for the same field."""

from __future__ import annotations

import re

from services.answer_validator import clean_number, normalise_date

_NON_WORD_RE = re.compile(r"[^\w\u0900-\u097F.]+")


def comparison_key(key: str, value) -> str:
    """Normalise a value so cosmetic differences are not treated as conflicts."""
    text = str(value or "").strip()
    if not text:
        return ""
    lowered = text.lower()
    if key in ("annual_income", "total_marks", "obtained_marks", "percentage"):
        number = clean_number(lowered)
        if number is not None:
            try:
                return f"{float(number):g}"
            except ValueError:
                pass
    if key in ("date_of_birth", "issue_date"):
        date = normalise_date(text)
        if date:
            return date.replace("/", "")
    return _NON_WORD_RE.sub(" ", lowered).strip()


def detect(key: str, candidates: list[dict]) -> dict:
    """Group candidates by comparable value and report a conflict."""
    groups: dict[str, list[dict]] = {}
    for candidate in candidates:
        groups.setdefault(comparison_key(key, candidate.get("value")), []).append(candidate)
    return {
        "conflict": len(groups) > 1,
        "groups": list(groups.values()),
        "distinct_values": [group[0].get("value") for group in groups.values() if group],
    }
