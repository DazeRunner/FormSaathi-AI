"""Start the background analysis and show its progress."""

from __future__ import annotations

import logging
import threading

from flask import Blueprint, g, redirect, render_template, url_for

from services import pipeline
from services.i18n import translate
from services.web_session import ensure_session, refresh_meta, set_notice, storage

logger = logging.getLogger("formsaathi.routes.analysis")

bp = Blueprint("form_analysis", __name__)


def _worker(store, token: str) -> None:
    try:
        pipeline.run_analysis(store, token)
    except Exception:
        # run_analysis records a user-facing error in the session; log only ids.
        logger.warning("Analysis failed for session %s", token[:8])


def launch_analysis(store, token: str) -> bool:
    """Queue an analysis run unless one is already in progress."""
    meta = store.load_meta(token)
    progress = meta.get("progress") or {}
    if progress.get("running"):
        return False
    meta["status"] = "analysing"
    meta["analysis_ready"] = False
    meta["output"] = None
    meta["progress"] = {
        "running": True,
        "phase": "queued",
        "percent": 2,
        "message": translate("processing_starting", meta.get("lang", "en")),
        "error": None,
        "finished_at": None,
    }
    store.save_meta(token, meta)
    store.clear_output(token)
    thread = threading.Thread(
        target=_worker, args=(store, token), daemon=True, name=f"analyse-{token[:8]}"
    )
    thread.start()
    return True


@bp.post("/analyse")
def analyse():
    token = ensure_session()
    meta = refresh_meta()
    if not meta.get("blank_form"):
        set_notice("warning", translate("error_no_form", g.lang))
        return redirect(url_for("upload.upload_page"))
    launch_analysis(storage(), token)
    return redirect(url_for("form_analysis.processing"))


@bp.get("/processing")
def processing():
    if not getattr(g, "token", None):
        return redirect(url_for("upload.upload_page"))
    meta = refresh_meta()
    progress = meta.get("progress") or {}
    if meta.get("status") in ("analysed", "reviewed", "generated") and not progress.get("running"):
        return redirect(url_for("mapping.results"))
    return render_template("processing.html", page="processing", progress=progress)
