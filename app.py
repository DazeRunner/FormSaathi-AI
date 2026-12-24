"""FormSaathi AI - application entry point.

Run locally:
    python app.py
Then open http://127.0.0.1:5000
"""

from __future__ import annotations

import logging
import os
import secrets

from flask import Flask, abort, g, redirect, render_template, request, url_for

import config as app_config
from routes import human_size
from routes.document_analysis import bp as document_analysis_bp
from routes.form_analysis import bp as form_analysis_bp
from routes.generate import bp as generate_bp
from routes.mapping import bp as mapping_bp
from routes.review import bp as review_bp
from routes.upload import bp as upload_bp
from services import cleanup_service, ocr_engine
from services.i18n import normalise_lang, translate
from services.rules import field_rules
from services.temp_storage import SessionExpired, TempStorage

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("formsaathi")

CSRF_EXEMPT_ENDPOINTS = {"upload.language"}


def create_app(config_object=app_config.Config) -> Flask:
    app = Flask(__name__)
    app.config.from_object(config_object)

    storage = TempStorage(
        root=app.config["TEMP_ROOT"],
        ttl_minutes=app.config["SESSION_TTL_MINUTES"],
        unfinished_ttl_minutes=app.config["UNFINISHED_SESSION_TTL_MINUTES"],
        max_file_bytes=app.config["MAX_FILE_BYTES"],
        max_pdf_pages=app.config["MAX_PDF_PAGES"],
        max_image_pixels=app.config["MAX_IMAGE_PIXELS"],
        max_documents=app.config["MAX_SUPPORTING_DOCUMENTS"],
    )
    app.extensions["storage"] = storage

    app.register_blueprint(upload_bp)
    app.register_blueprint(form_analysis_bp)
    app.register_blueprint(document_analysis_bp)
    app.register_blueprint(mapping_bp)
    app.register_blueprint(review_bp)
    app.register_blueprint(generate_bp)

    app.add_template_filter(human_size, "filesize")

    def pretty_key(key):
        spec = field_rules().get("canonical_fields", {}).get(key, {})
        language = "hi" if getattr(g, "lang", "en") == "hi" else "en"
        return spec.get(language) or str(key).replace("_", " ").title()

    app.add_template_filter(pretty_key, "pretty_key")

    # ------------------------------------------------------------------
    # Session loading, expiry and CSRF protection
    # ------------------------------------------------------------------
    @app.before_request
    def load_session():
        g.storage = storage
        g.token = None
        g.meta = None
        g.lang = "en"
        g.csrf_token = None
        g.new_cookie = None
        g.expired = False

        cookie_name = app.config["SESSION_COOKIE_NAME"]
        token = request.cookies.get(cookie_name)
        if token:
            if storage.exists(token):
                if storage.is_expired(token):
                    storage.delete_session(token)
                    g.expired = True
                else:
                    try:
                        g.token = token
                        g.meta = storage.load_meta(token)
                        g.lang = normalise_lang(g.meta.get("lang"))
                        g.csrf_token = g.meta.get("csrf")
                        storage.touch(token)
                    except SessionExpired:
                        g.expired = True
            else:
                g.expired = True

        if request.method == "POST" and request.endpoint not in CSRF_EXEMPT_ENDPOINTS:
            if not g.token:
                # Every state-changing form requires an established session.
                abort(400, description="Session missing or expired.")
            supplied = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token")
            if (
                not g.csrf_token
                or not supplied
                or not secrets.compare_digest(str(supplied), str(g.csrf_token))
            ):
                abort(400, description="Security token missing or invalid.")

    @app.after_request
    def harden_response(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault(
            "Permissions-Policy", "geolocation=(), microphone=(), camera=()"
        )
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data: blob:; "
            "style-src 'self' 'unsafe-inline'; script-src 'self'; "
            "frame-src 'self'; object-src 'self'; font-src 'self' data:; "
            "connect-src 'self'; base-uri 'self'; form-action 'self'",
        )
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store, max-age=0"
            response.headers["Pragma"] = "no-cache"
        cookie_name = app.config["SESSION_COOKIE_NAME"]
        if getattr(g, "new_cookie", None):
            response.set_cookie(
                cookie_name,
                g.new_cookie,
                max_age=app.config["SESSION_TTL_MINUTES"] * 60,
                httponly=True,
                samesite=app.config["SESSION_COOKIE_SAMESITE"],
                secure=app.config["SESSION_COOKIE_SECURE"],
                path="/",
            )
        if getattr(g, "expired", False):
            response.delete_cookie(cookie_name, path="/")
        return response

    # ------------------------------------------------------------------
    # Template helpers
    # ------------------------------------------------------------------
    @app.context_processor
    def inject_globals():
        return {
            "t": lambda key, **kwargs: translate(key, getattr(g, "lang", "en"), **kwargs),
            "lang": getattr(g, "lang", "en"),
            "csrf_token": getattr(g, "csrf_token", None),
            "session_active": bool(getattr(g, "token", None)),
            "session_expired": getattr(g, "expired", False),
            "ttl_minutes": app.config["SESSION_TTL_MINUTES"],
            "app_name": "FormSaathi AI",
            "ocr_available": ocr_engine.status().get("available", False),
        }

    # ------------------------------------------------------------------
    # Friendly error pages
    # ------------------------------------------------------------------
    @app.errorhandler(400)
    def bad_request(error):
        message = translate("csrf_error", getattr(g, "lang", "en"))
        return render_template("error.html", page="error", code=400, message=message), 400

    @app.errorhandler(404)
    def not_found(error):
        return (
            render_template(
                "error.html", page="error", code=404,
                message=translate("error_not_found", getattr(g, "lang", "en")),
            ),
            404,
        )

    @app.errorhandler(413)
    def too_large(error):
        max_mb = app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024)
        return (
            render_template(
                "error.html", page="error", code=413,
                message=translate("error_request_too_large", getattr(g, "lang", "en"), max_mb=max_mb),
            ),
            413,
        )

    @app.errorhandler(500)
    def server_error(error):
        logger.exception("Unhandled application error")
        return (
            render_template(
                "error.html", page="error", code=500,
                message=translate("error_generic", getattr(g, "lang", "en")),
            ),
            500,
        )

    # Start the abandoned-session sweeper once per process.
    if not app.config.get("TESTING"):
        if os.environ.get("WERKZEUG_RUN_MAIN") == "true" or not app.debug:
            cleanup_service.start_cleanup_thread(
                storage, app.config["CLEANUP_INTERVAL_SECONDS"]
            )

    return app


app = create_app()


if __name__ == "__main__":
    app.run(
        host="127.0.0.1",
        port=int(os.environ.get("PORT", 5000)),
        debug=os.environ.get("FORMSAATHI_DEBUG", "").lower() in {"1", "true", "yes"},
    )
