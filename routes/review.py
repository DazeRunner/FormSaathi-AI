"""Mandatory review step: every field must be confirmed or marked unavailable."""

from __future__ import annotations

import time

from flask import Blueprint, g, redirect, render_template, request, url_for

from services import answer_validator
from services.i18n import translate
from services.rules import field_rules
from services.web_session import (
    load_analysis,
    load_review,
    pop_notice,
    refresh_meta,
    set_notice,
    storage,
)

bp = Blueprint("review", __name__)


def _options_for(key: str | None):
    if not key:
        return None
    spec = field_rules().get("canonical_fields", {}).get(key, {})
    return spec.get("options")


def _build_rows(analysis: dict, decisions: dict, submitted: dict | None = None) -> list[dict]:
    submitted = submitted or {}
    rows = []
    for item in analysis.get("mapping", []):
        field_id = item["field_id"]
        decision = decisions.get(field_id)
        display_value = item.get("value") or ""
        effective = item.get("status", "missing")
        if decision:
            effective = "confirmed" if decision.get("status") == "confirmed" else "blank"
            display_value = decision.get("value", "") if effective == "confirmed" else ""
        if field_id in submitted:
            display_value = submitted[field_id]
        rows.append(
            {
                **item,
                "decision": decision,
                "display_value": display_value,
                "effective_status": effective,
                "options": _options_for(item.get("canonical_key")),
            }
        )
    return rows


def _unresolved(rows: list[dict]) -> list[dict]:
    return [row for row in rows if row.get("status") != "skip" and not row.get("decision")]


@bp.get("/review")
def review_page():
    if not getattr(g, "token", None):
        return redirect(url_for("upload.upload_page"))
    analysis = load_analysis()
    if not analysis:
        set_notice("warning", translate("error_no_analysis", g.lang))
        return redirect(url_for("upload.upload_page"))

    decisions = load_review()
    rows = _build_rows(analysis, decisions)
    pending = _unresolved(rows)
    return render_template(
        "review.html",
        page="review",
        analysis=analysis,
        rows=rows,
        summary=analysis.get("summary", {}),
        unresolved=pending,
        errors={},
        notice=pop_notice(),
    )


@bp.post("/review")
def save_review():
    if not getattr(g, "token", None):
        return redirect(url_for("upload.upload_page"))
    analysis = load_analysis()
    if not analysis:
        set_notice("warning", translate("error_no_analysis", g.lang))
        return redirect(url_for("upload.upload_page"))

    store = storage()
    mapping = analysis.get("mapping", [])
    confirm_all = request.form.get("confirm_all") == "1"
    decisions: dict[str, dict] = {}
    errors: dict[str, str] = {}
    submitted: dict[str, str] = {}

    for item in mapping:
        field_id = item["field_id"]
        if item.get("status") == "skip":
            continue
        value = (request.form.get(f"value_{field_id}") or "").strip()
        submitted[field_id] = value

        if request.form.get(f"blank_{field_id}") == "on":
            decisions[field_id] = {
                "status": "blank",
                "value": "",
                "decided_at": time.time(),
                "edited": False,
            }
            continue

        if confirm_all:
            if value:
                decisions[field_id] = {
                    "status": "confirmed",
                    "value": value,
                    "decided_at": time.time(),
                    "edited": value != (item.get("value") or ""),
                }
            continue

        if request.form.get(f"confirm_{field_id}") == "on":
            if not value:
                errors[field_id] = translate("value_required", g.lang)
                continue
            validation = answer_validator.validate(
                item.get("field_type", "text"),
                value,
                _options_for(item.get("canonical_key")),
                key=item.get("canonical_key"),
            )
            decisions[field_id] = {
                "status": "confirmed",
                "value": validation.get("normalized") or value,
                "decided_at": time.time(),
                "edited": value != (item.get("value") or ""),
                "validation": validation,
            }

    if errors:
        rows = _build_rows(analysis, decisions, submitted)
        return (
            render_template(
                "review.html",
                page="review",
                analysis=analysis,
                rows=rows,
                summary=analysis.get("summary", {}),
                unresolved=_unresolved(rows),
                errors=errors,
                notice=None,
            ),
            400,
        )

    store.save_json(g.token, "review.json", decisions)
    rows = _build_rows(analysis, decisions)
    pending = _unresolved(rows)

    meta = refresh_meta()
    meta["status"] = "reviewed" if not pending else "analysed"
    store.save_meta(g.token, meta)

    if pending:
        set_notice("warning", translate("review_pending", g.lang, count=len(pending)))
    else:
        set_notice("success", translate("review_saved", g.lang))
    return redirect(url_for("review.review_page"))
