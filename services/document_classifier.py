"""Rule-based classification of supporting documents.

The classifier scores every category with weighted phrases (English + Hindi),
applies negative keywords, and only accepts a category above its minimum score.
No machine learning is involved, which keeps behaviour inspectable and fixes
simple: edit ``data/document_rules.json``.
"""

from __future__ import annotations

import re

from services.label_matcher import normalise
from services.rules import document_rules

WORD_RE_CACHE: dict[str, re.Pattern] = {}


def _phrase_pattern(phrase: str) -> re.Pattern:
    pattern = WORD_RE_CACHE.get(phrase)
    if pattern is None:
        escaped = r"\s+".join(re.escape(part) for part in phrase.split())
        pattern = re.compile(r"(?<!\w)" + escaped + r"(?!\w)", re.IGNORECASE | re.UNICODE)
        WORD_RE_CACHE[phrase] = pattern
    return pattern


def _count(phrase: str, text: str) -> int:
    if not phrase:
        return 0
    if re.fullmatch(r"[a-z0-9 .()/'-]+", phrase):
        return len(_phrase_pattern(phrase).findall(text))
    # Hindi / mixed phrases: normalised substring match.
    return 1 if phrase in text else 0


def classify(text: str, rules: dict | None = None) -> dict:
    """Return the most likely category with a confidence and evidence."""
    rules = rules or document_rules()
    haystack = normalise(text)
    raw_lower = (text or "").lower()

    scores: dict[str, float] = {}
    evidence: dict[str, list[str]] = {}
    for category, spec in rules.get("categories", {}).items():
        score = 0.0
        hits: list[str] = []
        for phrase, weight in spec.get("strong_keywords", {}).items():
            occurrences = _count(normalise(phrase), haystack) if phrase.isascii() else _count(phrase, raw_lower)
            if occurrences:
                score += float(weight) * min(occurrences, 3)
                hits.append(phrase)
        for phrase, weight in spec.get("weak_keywords", {}).items():
            occurrences = _count(normalise(phrase), haystack) if phrase.isascii() else _count(phrase, raw_lower)
            if occurrences:
                score += float(weight) * min(occurrences, 2)
                hits.append(phrase)
        for phrase, weight in spec.get("negative_keywords", {}).items():
            occurrences = _count(normalise(phrase), haystack) if phrase.isascii() else _count(phrase, raw_lower)
            if occurrences:
                score += float(weight)
        scores[category] = round(score, 2)
        evidence[category] = hits

    ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    top_category, top_score = ranked[0] if ranked else (None, 0.0)
    second_score = ranked[1][1] if len(ranked) > 1 else 0.0

    if top_category is None:
        return {
            "category": "unknown",
            "confidence": 0.0,
            "scores": scores,
            "matched": [],
            "label_en": rules.get("unknown_label_en", "Unrecognised document"),
            "label_hi": rules.get("unknown_label_hi", "अपरिचित दस्तावेज़"),
        }

    spec = rules["categories"][top_category]
    min_score = float(spec.get("min_score", 3.0))
    if top_score < min_score:
        return {
            "category": "unknown",
            "confidence": round(min(0.35, max(0.1, top_score / max(min_score, 0.1) * 0.35)), 3),
            "scores": scores,
            "matched": [],
            "label_en": rules.get("unknown_label_en", "Unrecognised document"),
            "label_hi": rules.get("unknown_label_hi", "अपरिचित दस्तावेज़"),
        }

    margin = max(0.0, top_score - second_score)
    confidence = min(0.97, 0.45 + 0.055 * top_score + 0.02 * margin)
    # Ambiguous documents deserve a lower confidence so the user checks them.
    if margin < 1.0:
        confidence = min(confidence, 0.62)

    return {
        "category": top_category,
        "confidence": round(confidence, 3),
        "scores": scores,
        "matched": evidence.get(top_category, [])[:8],
        "label_en": spec.get("label_en", top_category),
        "label_hi": spec.get("label_hi", top_category),
    }


def category_label(category: str, lang: str = "en", rules: dict | None = None) -> str:
    rules = rules or document_rules()
    if category in rules.get("categories", {}):
        spec = rules["categories"][category]
        return spec.get("label_hi" if lang == "hi" else "label_en", category)
    if category == "unknown":
        return rules.get("unknown_label_hi" if lang == "hi" else "unknown_label_en", category)
    return category
