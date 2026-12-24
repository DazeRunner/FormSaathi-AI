"""Document previews, source viewing and manual classification fixes."""

from __future__ import annotations

from flask import Blueprint, abort, g, redirect, request, send_file, url_for

from routes.form_analysis import launch_analysis
from services.i18n import translate
from services.rules import document_rules
from services.temp_storage import StorageError
from services.web_session import ensure_session, refresh_meta, set_notice, storage

bp = Blueprint("document_analysis", __name__)

MIME_TYPES = {"pdf": "application/pdf", "jpg": "image/jpeg", "png": "image/png"}


def _find_record(meta: dict, doc_id: str) -> dict | None:
    candidates = [meta.get("blank_form")] + list(meta.get("documents", []))
    for record in candidates:
        if record and record.get("id") == doc_id:
            return record
    return None


@bp.get("/source/<doc_id>")
def source(doc_id: str):
    if not getattr(g, "token", None):
        abort(404)
    meta = refresh_meta()
    record = _find_record(meta, doc_id)
    if not record:
        abort(404)
    try:
        path = storage().resolve(g.token, record["stored"])
    except StorageError:
        abort(404)
    return send_file(
        path,
        mimetype=MIME_TYPES.get(record.get("kind"), "application/octet-stream"),
        as_attachment=False,
        download_name=record.get("filename") or "document",
        conditional=True,
    )


@bp.get("/preview-file/<doc_id>")
def preview_file(doc_id: str):
    if not getattr(g, "token", None):
        abort(404)
    meta = refresh_meta()
    record = _find_record(meta, doc_id)
    if not record or not record.get("preview"):
        abort(404)
    try:
        path = storage().resolve(g.token, record["preview"])
    except StorageError:
        abort(404)
    return send_file(path, mimetype="image/png", as_attachment=False, max_age=0)


@bp.post("/documents/<doc_id>/category")
def correct_category(doc_id: str):
    token = ensure_session()
    store = storage()
    meta = store.load_meta(token)
    documents = meta.get("documents", [])
    record = next((item for item in documents if item.get("id") == doc_id), None)
    if record is None:
        set_notice("danger", translate("error_generic", g.lang))
        return redirect(url_for("mapping.results"))

    category = request.form.get("category") or "auto"
    valid = set(document_rules()["categories"].keys()) | {"unknown", "auto"}
    if category not in valid:
        category = "auto"
    record["category_override"] = None if category == "auto" else category
    meta["documents"] = documents
    meta["analysis_ready"] = False
    meta["output"] = None
    store.save_meta(token, meta)
    store.save_json(token, "analysis.json", {})
    store.save_json(token, "review.json", {})
    launch_analysis(store, token)
    set_notice("success", translate("notice_category_updated", g.lang))
    return redirect(url_for("form_analysis.processing"))
