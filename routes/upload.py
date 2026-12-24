"""Home page, language selection and document uploads."""

from __future__ import annotations

from flask import (
    Blueprint,
    current_app,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)

from routes import friendly_upload_error, valid_next_url
from services import ocr_engine, pdf_extractor
from services.i18n import normalise_lang, translate
from services.temp_storage import StorageError
from services.web_session import ensure_session, pop_notice, refresh_meta, set_notice, storage

bp = Blueprint("upload", __name__)


def _make_preview(store, token: str, record: dict) -> str | None:
    destination = store.session_dir(token) / "previews" / f"{record['id']}.png"
    try:
        source = store.resolve(token, record["stored"])
    except StorageError:
        return None
    if pdf_extractor.save_preview(source, record["kind"], destination):
        return f"previews/{destination.name}"
    return None


def _delete_record_files(store, token: str, record: dict | None) -> None:
    if not record:
        return
    store.delete_relative(token, record.get("stored"))
    if record.get("preview"):
        store.delete_relative(token, record["preview"])


def reset_analysis(store, token: str, meta: dict, status: str = "uploaded") -> None:
    """Clear derived data whenever the inputs change."""
    meta["analysis_ready"] = False
    meta["status"] = status
    meta["output"] = None
    meta["progress"] = {
        "running": False,
        "phase": "idle",
        "percent": 0,
        "message": "",
        "error": None,
        "finished_at": None,
    }
    store.save_meta(token, meta)
    store.save_json(token, "analysis.json", {})
    store.save_json(token, "review.json", {})
    store.clear_output(token)


@bp.get("/")
def index():
    return render_template("index.html", page="home")


@bp.post("/language")
def language():
    lang = normalise_lang(request.form.get("lang"))
    token = ensure_session()
    meta = refresh_meta()
    meta["lang"] = lang
    storage().save_meta(token, meta)
    g.lang = lang
    return redirect(valid_next_url(request.form.get("next")))


@bp.get("/upload")
def upload_page():
    token = ensure_session()
    meta = refresh_meta()
    return render_template(
        "upload.html",
        page="upload",
        blank_form=meta.get("blank_form"),
        documents=meta.get("documents", []),
        notice=pop_notice(),
        ocr=ocr_engine.status(),
        max_docs=current_app.config["MAX_SUPPORTING_DOCUMENTS"],
        max_mb=current_app.config["MAX_FILE_BYTES"] // (1024 * 1024),
        ocr_language=meta.get("ocr_language", "en"),
        max_pages=current_app.config["MAX_PDF_PAGES"],
    )


@bp.post("/upload/form")
def upload_form():
    token = ensure_session()
    store = storage()
    upload = request.files.get("form_file")
    if not upload or not upload.filename:
        set_notice("danger", translate("error_no_file", g.lang))
        return redirect(url_for("upload.upload_page"))

    try:
        record = store.save_upload(token, upload)
    except StorageError as exc:
        set_notice("danger", friendly_upload_error(exc, g.lang))
        return redirect(url_for("upload.upload_page"))

    record["preview"] = _make_preview(store, token, record)
    meta = store.load_meta(token)
    _delete_record_files(store, token, meta.get("blank_form"))
    meta["blank_form"] = record
    reset_analysis(store, token, meta)
    set_notice("success", translate("notice_form_uploaded", g.lang))
    return redirect(url_for("upload.upload_page"))


@bp.post("/upload/form/remove")
def remove_form():
    token = ensure_session()
    store = storage()
    meta = store.load_meta(token)
    _delete_record_files(store, token, meta.get("blank_form"))
    meta["blank_form"] = None
    reset_analysis(store, token, meta)
    set_notice("success", translate("notice_form_removed", g.lang))
    return redirect(url_for("upload.upload_page"))


@bp.post("/upload/documents")
def upload_documents():
    token = ensure_session()
    store = storage()
    files = [item for item in request.files.getlist("documents") if item and item.filename]
    if not files:
        set_notice("danger", translate("error_no_file", g.lang))
        return redirect(url_for("upload.upload_page"))

    meta = store.load_meta(token)
    documents = list(meta.get("documents", []))
    max_docs = int(current_app.config["MAX_SUPPORTING_DOCUMENTS"])
    errors: list[str] = []
    saved = 0

    for upload in files:
        if len(documents) >= max_docs:
            errors.append(translate("notice_too_many", g.lang, max=max_docs))
            break
        try:
            record = store.save_upload(token, upload)
        except StorageError as exc:
            errors.append(friendly_upload_error(exc, g.lang))
            continue
        record["preview"] = _make_preview(store, token, record)
        record["category_override"] = None
        documents.append(record)
        saved += 1

    if saved:
        meta["documents"] = documents
        reset_analysis(store, token, meta)
        set_notice("success", translate("notice_documents_added", g.lang, count=saved))
    if errors:
        set_notice("danger", " ".join(errors))
    return redirect(url_for("upload.upload_page"))


@bp.post("/upload/documents/<doc_id>/remove")
def remove_document(doc_id: str):
    token = ensure_session()
    store = storage()
    meta = store.load_meta(token)
    documents = meta.get("documents", [])
    kept = []
    removed = None
    for record in documents:
        if record.get("id") == doc_id:
            removed = record
        else:
            kept.append(record)
    if removed:
        _delete_record_files(store, token, removed)
        meta["documents"] = kept
        reset_analysis(store, token, meta)
        set_notice("success", translate("notice_document_removed", g.lang))
    return redirect(url_for("upload.upload_page"))


@bp.post("/upload/documents/<doc_id>/replace")
def replace_document(doc_id: str):
    token = ensure_session()
    store = storage()
    upload = request.files.get("document_file")
    if not upload or not upload.filename:
        set_notice("danger", translate("error_no_file", g.lang))
        return redirect(url_for("upload.upload_page"))

    meta = store.load_meta(token)
    documents = meta.get("documents", [])
    existing = next((record for record in documents if record.get("id") == doc_id), None)
    if existing is None:
        set_notice("danger", translate("error_generic", g.lang))
        return redirect(url_for("upload.upload_page"))

    try:
        record = store.save_upload(token, upload)
    except StorageError as exc:
        set_notice("danger", friendly_upload_error(exc, g.lang))
        return redirect(url_for("upload.upload_page"))

    record["preview"] = _make_preview(store, token, record)
    record["category_override"] = None
    _delete_record_files(store, token, existing)
    meta["documents"] = [record if item.get("id") == doc_id else item for item in documents]
    reset_analysis(store, token, meta)
    set_notice("success", translate("notice_document_replaced", g.lang))
    return redirect(url_for("upload.upload_page"))


@bp.post("/settings")
def settings():
    token = ensure_session()
    meta = refresh_meta()
    lang = request.form.get("lang")
    ocr_language = request.form.get("ocr_language")
    if lang in ("en", "hi"):
        meta["lang"] = lang
        g.lang = lang
    if ocr_language in ("en", "hi", "both"):
        meta["ocr_language"] = ocr_language
    storage().save_meta(token, meta)
    set_notice("success", translate("notice_settings_saved", g.lang))
    return redirect(valid_next_url(request.form.get("next")) or url_for("upload.upload_page"))


@bp.get("/api/status")
def api_status():
    if not getattr(g, "token", None):
        return jsonify({"status": "expired", "redirect": url_for("upload.index")})
    meta = refresh_meta()
    progress = meta.get("progress") or {}
    status = meta.get("status")
    ready = status in ("analysed", "reviewed", "generated") and not progress.get("running")
    return jsonify(
        {
            "status": status,
            "progress": progress,
            "redirect": url_for("mapping.results") if ready else None,
        }
    )
