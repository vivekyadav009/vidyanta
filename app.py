"""Main entry point and Flask app factory for VIDYANTA."""

import os
from urllib.parse import urlparse
from flask import Flask, Response, jsonify, render_template, request, send_file
from werkzeug.exceptions import HTTPException
from config import Config
from models import db
from routes import register_blueprints
from services.branding_service import get_platform_branding
from services.migrations import run_startup_migrations


def _wants_json() -> bool:
    """Return True when the request targets /api/* or explicitly prefers JSON."""
    if request.path.startswith("/api/"):
        return True
    best = request.accept_mimetypes.best_match(["application/json", "text/html"])
    return (
        best == "application/json"
        and request.accept_mimetypes[best] > request.accept_mimetypes["text/html"]
    )


def create_app(config_class=Config) -> Flask:
    """Create and configure the platform Flask application."""
    app = Flask(
        __name__,
        template_folder="templates",
        static_folder="static",
        instance_relative_config=True,
    )
    app.config.from_object(config_class)

    db.init_app(app)
    register_blueprints(app)

    @app.before_request
    def protect_mutating_requests():
        """Reject cross-origin state-changing API requests (CSRF protection)."""
        if request.method not in {"POST", "PUT", "PATCH", "DELETE"}:
            return None

        origin = request.headers.get("Origin")
        referer = request.headers.get("Referer")
        source = origin or referer
        if not source:
            return None

        source_host = urlparse(source).netloc
        request_host = request.host
        if source_host.casefold() != request_host.casefold():
            if _wants_json():
                return jsonify({"error": "Cross-origin request blocked."}), 403
            return Response("Cross-origin request blocked.", status=403)
        return None

    @app.after_request
    def add_security_headers(response):
        """Add browser security headers and prevent private API caching."""
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Permissions-Policy",
            "camera=(), microphone=(), geolocation=(), payment=()",
        )
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
            "script-src 'self' 'unsafe-inline'; connect-src 'self'; font-src 'self'; "
            "frame-ancestors 'none'; base-uri 'self'; form-action 'self'",
        )
        if request.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store, private, max-age=0")
            response.headers.setdefault("Pragma", "no-cache")
        if request.is_secure:
            response.headers.setdefault(
                "Strict-Transport-Security",
                "max-age=31536000; includeSubDomains",
            )
        return response

    @app.context_processor
    def inject_branding():
        return {"brand": get_platform_branding()}

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/favicon.ico")
    def favicon():
        from services.branding_service import get_uploaded_favicon

        favicon_file = get_uploaded_favicon()
        if favicon_file:
            return send_file(favicon_file, mimetype=get_platform_branding()["favicon_mime"])
        return Response(status=204)

    @app.get("/api/branding")
    def public_branding():
        return jsonify({"branding": get_platform_branding()})

    @app.errorhandler(404)
    def handle_404(err):
        brand = get_platform_branding()
        if _wants_json():
            return jsonify({"error": "Requested resource not found."}), 404
        return (
            render_template(
                "error.html",
                code=404,
                title="Page Not Found",
                message=f"The page '{request.path}' does not exist on {brand['name']}.",
            ),
            404,
        )

    @app.errorhandler(413)
    def handle_413(err):
        if _wants_json():
            return jsonify({"error": "Uploaded file exceeds 4 MB limit."}), 413
        return (
            render_template(
                "error.html",
                code=413,
                title="File Too Large",
                message="Uploaded files must be 4 MB or smaller.",
            ),
            413,
        )

    @app.errorhandler(HTTPException)
    def handle_http_exception(err):
        if _wants_json():
            return jsonify({"error": err.description}), err.code
        return (
            render_template(
                "error.html",
                code=err.code or 500,
                title=err.name or "Error",
                message=err.description or "An error occurred while processing your request.",
            ),
            err.code or 500,
        )

    @app.errorhandler(Exception)
    def handle_unexpected_error(err):
        app.logger.exception("Unhandled error: %s", err)
        if _wants_json():
            return jsonify({"error": "An unexpected internal server error occurred."}), 500
        return (
            render_template(
                "error.html",
                code=500,
                title="Internal Server Error",
                message="Something unexpected went wrong on the server.",
            ),
            500,
        )

    with app.app_context():
        run_startup_migrations()

    return app


app = create_app()

if __name__ == "__main__":
    port = int(os.getenv("PORT", app.config.get("PORT", 5000)))
    app.run(host="127.0.0.1", port=port, debug=False)
