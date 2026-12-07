from flask import jsonify, request
from werkzeug.exceptions import HTTPException

from l10n import _


def error(message, status):
    """Uniform error body for the whole API: {"error": "..."}. A message given as an English
    constant is translated here too (a text already translated by the caller stays as it is)."""
    return jsonify({"error": _(message) if isinstance(message, str) else message}), status


def register_error_handlers(app):
    @app.errorhandler(413)
    def too_large(e):
        if request.path.startswith("/api/requests"):
            mb = app.config["MAX_REQUEST_SIZE"] // (1024 * 1024)
            return error(_("The request is too large: all files together must be under %(mb)s MB.", mb=mb), 413)
        mb = app.config["MAX_FILE_SIZE"] // (1024 * 1024)
        return error(_("File exceeds the maximum size of %(mb)s MB.", mb=mb), 413)

    @app.errorhandler(HTTPException)
    def http_error(e):
        if request.path.startswith("/api/"):
            return error(e.description if e.code != 404 else _("Not found."), e.code)
        return e

    @app.errorhandler(Exception)
    def unexpected(e):
        app.logger.exception("Unhandled error")
        if request.path.startswith("/api/"):
            return error(_("Internal server error."), 500)
        return _("Internal server error."), 500
