"""Type-aware validation of extracted values.

Validation never invents or silently fixes a value. It returns a normalised
form (for example ``1,20,000`` -> ``120000``) plus a message, and callers mark
anything invalid as needing review.
"""

from __future__ import annotations

import re

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
DATE_SEPARATED_RE = re.compile(r"^(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{2,4})$")
ISO_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11,
    "december": 12, "jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dec": 12,
}

PLACEHOLDERS = {"", "-", "--", "na", "n/a", "nil", "none", "null", "not available"}


def normalise_date(value: str) -> str | None:
    """Return dd/mm/yyyy when the date is unambiguous, else None."""
    text = str(value or "").strip()
    match = DATE_SEPARATED_RE.match(text)
    if match:
        day, month, year = int(match.group(1)), int(match.group(2)), int(match.group(3))
        if year < 100:
            year += 1900 if year > 30 else 2000
        if _is_valid(day, month, year):
            return f"{day:02d}/{month:02d}/{year:04d}"
        return None
    match = ISO_DATE_RE.match(text)
    if match:
        year, month, day = int(match.group(1)), int(match.group(2)), int(match.group(3))
        if _is_valid(day, month, year):
            return f"{day:02d}/{month:02d}/{year:04d}"
        return None
    match = re.match(r"^(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})$", text)
    if match:
        day = int(match.group(1))
        month = MONTHS.get(match.group(2).lower())
        year = int(match.group(3))
        if month and _is_valid(day, month, year):
            return f"{day:02d}/{month:02d}/{year:04d}"
    return None


def _is_valid(day: int, month: int, year: int) -> bool:
    if not (1 <= day <= 31 and 1 <= month <= 12 and 1900 <= year <= 2100):
        return False
    lengths = [31, 29 if _leap(year) else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    return day <= lengths[month - 1]


def _leap(year: int) -> bool:
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)


def clean_number(value: str) -> str | None:
    text = str(value or "")
    text = re.sub(r"(?i)\b(rs|inr|rupees|only)\b\.?", " ", text)
    text = text.replace("₹", " ").replace(",", "")
    match = re.search(r"-?\d+(?:\.\d{1,2})?", text)
    if not match:
        return None
    number = match.group(0)
    if "." in number:
        number = number.rstrip("0").rstrip(".")
    return number


def validate(field_type: str, value, options: list[str] | None = None, key: str | None = None) -> dict:
    """Return ``{"valid": bool, "message": str, "normalized": str}``."""
    text = str(value or "").strip()
    if text.lower() in PLACEHOLDERS:
        return {"valid": False, "message": "No usable value was found.", "normalized": ""}

    field_type = (field_type or "text").lower()
    if field_type == "date":
        normalised = normalise_date(text)
        if normalised:
            return {"valid": True, "message": "", "normalized": normalised}
        if re.fullmatch(r"\d{4}", text):
            return {
                "valid": False,
                "message": "Only a year is printed; the full date is needed.",
                "normalized": text,
            }
        return {"valid": False, "message": "Date is not in a recognised format (dd/mm/yyyy).", "normalized": text}

    if field_type in ("number", "digits", "phone", "pincode", "aadhaar", "percentage"):
        if field_type == "phone":
            digits = re.sub(r"\D", "", text)
            if digits.startswith("91") and len(digits) == 12:
                digits = digits[2:]
            if re.fullmatch(r"\d{10}", digits):
                return {"valid": True, "message": "", "normalized": digits}
            return {
                "valid": False,
                "message": "Mobile numbers need 10 digits.",
                "normalized": text,
            }
        if field_type == "aadhaar":
            if re.search(r"[xX*]", text):
                return {
                    "valid": False,
                    "message": "The Aadhaar number is masked on the source document.",
                    "normalized": text,
                }
            digits = re.sub(r"\D", "", text)
            if re.fullmatch(r"\d{12}", digits):
                return {"valid": True, "message": "", "normalized": digits}
            return {
                "valid": False,
                "message": "Aadhaar numbers have 12 digits.",
                "normalized": text,
            }
        cleaned = clean_number(text)
        if cleaned is None:
            return {"valid": False, "message": "This field expects a number.", "normalized": text}
        if field_type == "pincode" and not re.fullmatch(r"\d{6}", cleaned):
            return {"valid": False, "message": "PIN codes have exactly 6 digits.", "normalized": cleaned}
        if field_type == "digits" and not re.fullmatch(r"\d+", cleaned):
            return {"valid": False, "message": "Digits only.", "normalized": cleaned}
        if field_type == "percentage" or key == "percentage":
            try:
                if not 0 <= float(cleaned) <= 100:
                    return {"valid": False, "message": "Percentage must be between 0 and 100.", "normalized": cleaned}
            except ValueError:
                return {"valid": False, "message": "Percentage is not numeric.", "normalized": cleaned}
        return {"valid": True, "message": "", "normalized": cleaned}

    if field_type == "email":
        if EMAIL_RE.match(text):
            return {"valid": True, "message": "", "normalized": text}
        return {"valid": False, "message": "This does not look like a valid email address.", "normalized": text}

    if field_type == "choice" and options:
        lowered = {option.lower() for option in options}
        if text.lower() in lowered:
            return {"valid": True, "message": "", "normalized": text}
        return {
            "valid": False,
            "message": "Value is not one of the options printed on the form.",
            "normalized": text,
        }

    if field_type == "address":
        if len(text) < 6:
            return {"valid": False, "message": "The address looks incomplete.", "normalized": text}
        return {"valid": True, "message": "", "normalized": text}

    # Default: free text.
    if len(text) < 2:
        return {"valid": False, "message": "Value is too short.", "normalized": text}
    if len(text) > 200:
        return {"valid": False, "message": "Value is unusually long for a form field.", "normalized": text[:200]}
    return {"valid": True, "message": "", "normalized": text}
