"""Flask application factory, logging setup, and error handling for Journal Sync."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from flask import Flask, abort, jsonify, request, send_from_directory
from werkzeug.exceptions import HTTPException, RequestEntityTooLarge
from werkzeug.middleware.proxy_fix import ProxyFix

from backend.config import MULTIPART_OVERHEAD_BYTES, Config
from backend.network import is_loopback_host
from backend.routes import health_bp, history_bp, upload_bp


class _LoopbackOnlyProxyFix:
    """Apply ProxyFix only when the immediate TCP peer is a loopback address.

    Prevents LAN clients from spoofing X-Forwarded-Proto or X-Forwarded-For
    if Flask is bound to 0.0.0.0 while TRUST_PROXY is enabled.
    """

    def __init__(self, wsgi_app: Any) -> None:
        self._direct_app = wsgi_app
        self._proxied_app = ProxyFix(wsgi_app, x_for=1, x_proto=1, x_host=1, x_port=1)

    def __call__(self, environ: dict[str, Any], start_response: Any) -> Any:
        if is_loopback_host(environ.get("REMOTE_ADDR")):
            return self._proxied_app(environ, start_response)
        return self._direct_app(environ, start_response)


def create_app(
    config_class: type[Config] | None = None,
    config_overrides: Mapping[str, Any] | None = None,
) -> Flask:
    """Create and configure the Flask application instance."""
    app = Flask(__name__, static_folder=None)

    active_config = config_class if config_class is not None else Config.from_env()
    app.config.from_object(active_config)

    if config_overrides:
        app.config.update(config_overrides)

    app.config["FRONTEND_DIR"] = Path(app.config["FRONTEND_DIR"]).resolve()
    app.config["ARCHIVE_DIR"] = Path(app.config["ARCHIVE_DIR"])
    app.config["MAX_UPLOAD_MB"] = int(app.config["MAX_UPLOAD_MB"])
    overhead = int(app.config.get("MULTIPART_OVERHEAD_BYTES", MULTIPART_OVERHEAD_BYTES))
    if not config_overrides or "MAX_CONTENT_LENGTH" not in config_overrides:
        app.config["MAX_CONTENT_LENGTH"] = (
            app.config["MAX_UPLOAD_MB"] * 1024 * 1024 + overhead
        )

    if app.config.get("TRUST_PROXY"):
        app.wsgi_app = _LoopbackOnlyProxyFix(app.wsgi_app)  # type: ignore[assignment]

    _configure_logging(app)
    _register_blueprints(app)
    _register_frontend_routes(app)
    _register_error_handlers(app)

    return app


def _configure_logging(app: Flask) -> None:
    """Configure structured application logging without duplicating handlers."""
    journal_logger = logging.getLogger("journal_sync")
    if not journal_logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(
            logging.Formatter(
                "%(asctime)s level=%(levelname)s logger=%(name)s %(message)s"
            )
        )
        journal_logger.addHandler(handler)
    journal_logger.setLevel(logging.DEBUG if app.config.get("DEBUG") else logging.INFO)


def _register_blueprints(app: Flask) -> None:
    """Register API route blueprints."""
    app.register_blueprint(health_bp)
    app.register_blueprint(upload_bp)
    app.register_blueprint(history_bp)


def _register_frontend_routes(app: Flask) -> None:
    """Serve the PWA frontend files during development."""
    frontend_dir = Path(app.config["FRONTEND_DIR"])

    @app.get("/")
    def serve_index():
        return send_from_directory(frontend_dir, "index.html")

    @app.get("/<path:asset_path>")
    def serve_frontend_asset(asset_path: str):
        if asset_path.startswith("api/") or asset_path == "api":
            abort(404)

        target = (frontend_dir / asset_path).resolve()
        if not target.is_relative_to(frontend_dir) or not target.is_file():
            abort(404)

        # Prevent stale service worker or manifest caching during local development.
        max_age = 0 if asset_path in {"sw.js", "manifest.json"} else None
        return send_from_directory(frontend_dir, asset_path, max_age=max_age)


def _register_error_handlers(app: Flask) -> None:
    """Register JSON error handlers for HTTP and unexpected errors."""

    @app.errorhandler(RequestEntityTooLarge)
    def handle_payload_too_large(_error: RequestEntityTooLarge):
        if request.path.startswith("/api"):
            return (
                jsonify(
                    {
                        "status": "error",
                        "message": "Uploaded file exceeds the maximum allowed size",
                    }
                ),
                413,
            )
        return (
            jsonify(
                {
                    "error": "Request Entity Too Large",
                    "message": "Uploaded file exceeds the maximum allowed size",
                    "status": 413,
                }
            ),
            413,
        )

    @app.errorhandler(HTTPException)
    def handle_http_exception(error: HTTPException):
        return (
            jsonify(
                {
                    "error": error.name,
                    "message": error.description,
                    "status": error.code,
                }
            ),
            error.code,
        )

    @app.errorhandler(Exception)
    def handle_unexpected_error(error: Exception):
        app.logger.exception("Unhandled exception: %s", type(error).__name__)
        return (
            jsonify(
                {
                    "error": "Internal Server Error",
                    "message": "An unexpected error occurred.",
                    "status": 500,
                }
            ),
            500,
        )
