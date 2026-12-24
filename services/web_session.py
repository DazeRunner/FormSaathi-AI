"""Request-scoped helpers around the temporary session store.

The browser only ever holds an opaque random token. Everything else (language,
uploads, extracted values) stays in the session folder on the server.
"""

from __future__ import annotations

import secrets
import time

from flask import current_app, g

from services.i18n import normalise_lang


def storage():
    return current_app.extensions["storage"]


def ensure_session() -> str:
    """Return the current token, creating a session lazily when needed."""
    if getattr(g, "token", None):
        return g.token
    store = storage()
    token = store.new_session()
    meta = store.load_meta(token)
    meta["csrf"] = secrets.token_urlsafe(24)
    meta["lang"] = normalise_lang(getattr(g, "lang", "en"))
    meta["notice"] = None
    store.save_meta(token, meta)
    g.token = token
    g.meta = meta
    g.lang = meta["lang"]
    g.csrf_token = meta["csrf"]
    g.new_cookie = token
    return token


def refresh_meta() -> dict:
    if getattr(g, "token", None):
        g.meta = storage().load_meta(g.token)
        g.lang = normalise_lang(g.meta.get("lang"))
    return g.meta


def set_notice(kind: str, text: str) -> None:
    token = ensure_session()
    store = storage()
    meta = store.load_meta(token)
    meta["notice"] = {"kind": kind, "text": text, "at": time.time()}
    store.save_meta(token, meta)


def pop_notice():
    if not getattr(g, "token", None):
        return None
    store = storage()
    try:
        meta = store.load_meta(g.token)
    except Exception:
        return None
    notice = meta.get("notice")
    if notice:
        meta["notice"] = None
        store.save_meta(g.token, meta)
    return notice


def load_analysis() -> dict:
    if not getattr(g, "token", None):
        return {}
    return storage().load_json(g.token, "analysis.json", {}) or {}


def load_review() -> dict:
    if not getattr(g, "token", None):
        return {}
    return storage().load_json(g.token, "review.json", {}) or {}
