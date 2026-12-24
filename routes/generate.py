"""Generate the completed form, preview it, download it, then delete the session."""

from __future__ import annotations

import logging
import re
import time
from pathlib import Path

from flask import (
    Blueprint,
    abort,
    current_app,
    g,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)

from services import pdf_generator
from services.i18n import translate
from services.temp_storage import StorageError
from services.web_session import (
    ensure_session,
    load_analysis,
    load_review,
    pop_notice,
    refresh_meta,
    set_notice,
    storage,
)

logger = logging.getLogger("formsaathi.routes.generate")

bp = Blueprint("generate", __name__)


def _pending(mapping: list[dict], decisions: dict) -> list[dict]:
    return [
        item
        for item in mapping
        if item.get("status") != "skip" and item.get("field_id") not in decisions
    ]


@bp.post("/generate")
def generate():
    token = ensure_session()
    store = storage()
    analysis = load_analysis()
    meta = refresh_meta()
    if not analysis:
        set_notice("warning", translate("error_no_analysis", g.lang))
        return redirect(url_for("upload.upload_page"))

    decisions = load_review()
    pending = _pending(analysis.get("mapping", []), decisions)
    if pending:
        set_notice("warning", translate("review_required", g.lang, count=len(pending)))
        return redirect(url_for("review.review_page"))

    try:
        form_path = store.resolve(token, analysis["form"]["analysis_pdf"])
    except (KeyError, StorageError):
        set_notice("danger", translate("error_generation", g.lang))
        return redirect(url_for("review.review_page"))

    store.clear_output(token)
    output_dir = store.session_dir(token) / "output"
    output_dir.mkdir(parents=True, exist_ok=True)

    try:
        result = pdf_generator.generate_outputs(
            form_path,
            analysis.get("form", {}),
            analysis.get("mapping", []),
            decisions,
            output_dir,
            current_app.config["FONT_PATH"],
            lang=meta.get("lang", "en"),
            form_name=analysis.get("form", {}).get("filename") or "application-form.pdf",
        )
    except Exception:
        logger.exception("Generation failed for session %s", token[:8])
        set_notice("danger", translate("error_generation", g.lang))
        return redirect(url_for("review.review_page"))

    meta["output"] = {
        **result,
        "generated_at": time.time(),
        "form_filename": analysis.get("form", {}).get("filename"),
        "lang": meta.get("lang", "en"),
    }
    meta["status"] = "generated"
    store.save_meta(token, meta)
    return redirect(url_for("generate.preview_page"))


@bp.get("/preview")
def preview_page():
    if not getattr(g, "token", None):
        return redirect(url_for("upload.upload_page"))
    meta = refresh_meta()
    analysis = load_analysis()
    output = (meta or {}).get("output")
    if not analysis or not output:
        set_notice("warning", translate("error_no_output", g.lang))
        return redirect(url_for("review.review_page"))
    return render_template(
        "preview.html",
        page="preview",
        output=output,
        analysis=analysis,
        mapping=analysis.get("mapping", []),
        decisions=load_review(),
        summary=analysis.get("summary", {}),
        notice=pop_notice(),
    )


@bp.get("/download/<kind>")
def download(kind: str):
    if not getattr(g, "token", None):
        abort(404)
    if kind not in ("form", "guide"):
        abort(404)
    meta = refresh_meta()
    output = (meta or {}).get("output") or {}
    filename = output.get("completed" if kind == "form" else "guide")
    if not filename:
        abort(404)
    store = storage()
    try:
        path = store.resolve(g.token, f"output/{filename}")
    except StorageError:
        abort(404)

    stem = Path(output.get("form_filename") or "application-form").stem
    safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._")[:48] or "application-form"
    download_name = (
        f"{safe_stem}-completed.pdf" if kind == "form" else f"{safe_stem}-completion-guide.pdf"
    )
    inline = request.args.get("inline") == "1"
    return send_file(
        path,
        mimetype="application/pdf",
        as_attachment=not inline,
        download_name=download_name,
        conditional=True,
        max_age=0,
    )


@bp.post("/finish")
def finish():
    token = getattr(g, "token", None)
    if token:
        storage().delete_session(token)
    g.token = None
    g.meta = None
    return redirect(url_for("generate.done"))


@bp.get("/done")
def done():
    return render_template("complete.html", page="done")
