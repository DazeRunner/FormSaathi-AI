"""Field-label normalisation and synonym matching (English + Hindi).

Used both when detecting fields on the blank form and when mapping extracted
values to those fields, so both stages agree on what a label means.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher

# Latin, Devanagari and digits survive; everything else becomes a space.
_NORMALISE_RE = re.compile(r"[^\w\u0900-\u097F]+", re.UNICODE)
_MULTISPACE_RE = re.compile(r"\s+")

NON_FILLABLE_KEY = "__non_fillable__"


def normalise(text: str) -> str:
    if not text:
        return ""
    cleaned = str(text).lower().replace("’", "'").replace("–", "-")
    # Printed hints like "(DD/MM/YYYY)" or "(Rs.)" are not part of the label.
    cleaned = re.sub(r"\([^)]*\)", " ", cleaned)
    cleaned = re.sub(r"\[[^\]]*\]", " ", cleaned)
    cleaned = _NORMALISE_RE.sub(" ", cleaned)
    return _MULTISPACE_RE.sub(" ", cleaned).strip()


def _tokens(text: str) -> set[str]:
    return {token for token in normalise(text).split() if token}


def _contains_phrase(haystack: str, needle: str) -> bool:
    """Whole-phrase containment with word boundaries (Unicode safe)."""
    if not needle:
        return False
    pattern = r"(?<!\w)" + re.escape(needle) + r"(?!\w)"
    return re.search(pattern, haystack, flags=re.UNICODE) is not None


def _is_excluded(norm_label: str, exclude_terms) -> bool:
    return any(_contains_phrase(norm_label, normalise(term)) for term in exclude_terms or [])


def _similarity(label: str, synonym: str) -> float:
    if label == synonym:
        return 1.0
    label_tokens = _tokens(label)
    synonym_tokens = _tokens(synonym)
    if not label_tokens or not synonym_tokens:
        return 0.0

    # Every synonym word appears as a whole word in the label.
    if synonym_tokens <= label_tokens:
        extra = len(label_tokens - synonym_tokens)
        if extra == 0:
            return 0.98
        if extra <= 2:
            return 0.90
        return 0.80
    ratio = SequenceMatcher(None, label, synonym).ratio()
    return ratio * 0.82 if ratio >= 0.82 else 0.0


def match_label(label: str, rules: dict | None = None) -> dict:
    """Return the best canonical field for a printed label.

    Result: ``{"key": str|None, "score": float, "synonym": str|None}``.
    Non-fillable labels (signature/photo) return ``NON_FILLABLE_KEY``.
    """
    if rules is None:
        from services.rules import field_rules

        rules = field_rules()

    norm = normalise(label)
    if not norm:
        return {"key": None, "score": 0.0, "synonym": None}

    threshold = float(rules.get("matching", {}).get("minimum_name_score", 0.55))

    # Signature / photograph areas must stay blank.
    non_fillable = rules.get("non_fillable", {}).get("keywords", [])
    best_non_fillable = 0.0
    for term in non_fillable:
        term_norm = normalise(term)
        if term_norm and _contains_phrase(norm, term_norm):
            best_non_fillable = max(best_non_fillable, 0.9 if norm == term_norm else 0.75)

    best_key, best_score, best_synonym = None, 0.0, None
    for key, spec in rules.get("canonical_fields", {}).items():
        exclude = spec.get("exclude", [])
        for synonym in spec.get("synonyms", []):
            syn_norm = normalise(synonym)
            if not syn_norm:
                continue
            if _is_excluded(norm, exclude):
                # The label carries a disqualifying word for this field, but an
                # exact synonym match (e.g. "father's name") is still valid.
                if normalise(synonym) != norm:
                    continue
            score = _similarity(norm, syn_norm)
            if score > best_score:
                best_key, best_score, best_synonym = key, score, synonym

    # Signature and photograph labels always win: those areas must stay blank.
    if best_non_fillable >= 0.75:
        return {"key": NON_FILLABLE_KEY, "score": round(best_non_fillable, 3), "synonym": None}

    if best_score < threshold:
        return {"key": None, "score": best_score, "synonym": best_synonym}
    return {"key": best_key, "score": round(best_score, 3), "synonym": best_synonym}


def looks_like_label(line: str, rules: dict | None = None) -> bool:
    """True when the line reads like a form label rather than a value."""
    norm = normalise(line)
    if len(norm) < 2 or len(norm) > 80:
        return False
    if re.fullmatch(r"[\d\s/.,:\-]+", norm):
        return False
    match = match_label(line, rules)
    return match["key"] is not None and match["score"] >= 0.6
