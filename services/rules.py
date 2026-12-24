"""Cached loaders for the JSON configuration files in ``data/``."""

from __future__ import annotations

import json
import logging
from functools import lru_cache
from pathlib import Path

logger = logging.getLogger("formsaathi.rules")

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


@lru_cache(maxsize=8)
def load_json(name: str) -> dict:
    path = DATA_DIR / name
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def field_rules() -> dict:
    return load_json("field_rules.json")


def document_rules() -> dict:
    return load_json("document_rules.json")


def translations() -> dict:
    return load_json("translations.json")
