"""Analysis results: form understanding, document reading and mapping summary."""

from __future__ import annotations

from flask import Blueprint, g, redirect, render_template, url_for

from services.i18n import translate
from services.rules import document_rules
from services.web_session import load_analysis, pop_notice, refresh_meta, set_notice, storage

bp = Blueprint("mapping", __name__)


@bp.get("/results")
def results():
    if not getattr(g, "token", None):
        return redirect(url_for("upload.upload_page"))
    meta = refresh_meta()
    analysis = load_analysis()
    if not analysis:
        progress = (meta.get("progress") or {}) if meta else {}
        if progress.get("running"):
            return redirect(url_for("form_analysis.processing"))
        set_notice("warning", translate("error_no_analysis", g.lang))
        return redirect(url_for("upload.upload_page"))

    categories = [
        {"key": key, "label_en": spec.get("label_en", key), "label_hi": spec.get("label_hi", key)}
        for key, spec in document_rules().get("categories", {}).items()
    ]
    return render_template(
        "results.html",
        page="results",
        analysis=analysis,
        form=analysis.get("form", {}),
        documents=analysis.get("documents", []),
        mapping=analysis.get("mapping", []),
        summary=analysis.get("summary", {}),
        categories=categories,
        notice=pop_notice(),
    )
