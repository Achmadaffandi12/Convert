import logging
import os
from logging.handlers import RotatingFileHandler

from flask import Flask, jsonify, render_template, request
from flask_wtf.csrf import CSRFError, CSRFProtect
from werkzeug.middleware.proxy_fix import ProxyFix

from config import Config
from database.db import db, init_db
from routes import register_blueprints

csrf = CSRFProtect()


def _configure_logging(app: Flask):
    log_dir = app.config.get("LOG_FOLDER", "logs")
    os.makedirs(log_dir, exist_ok=True)
    log_path = os.path.join(log_dir, "app.log")
    handler = RotatingFileHandler(log_path, maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8")
    handler.setLevel(logging.INFO)
    formatter = logging.Formatter("[%(asctime)s] %(levelname)s in %(module)s: %(message)s")
    handler.setFormatter(formatter)
    if not app.logger.handlers:
        app.logger.addHandler(handler)
    app.logger.setLevel(logging.INFO)


def create_app(config_class=Config) -> Flask:
    app = Flask(__name__)
    app.config.from_object(config_class)
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    for folder_key in ("UPLOAD_FOLDER", "EXPORT_FOLDER", "LOG_FOLDER", "SAMPLE_FOLDER"):
        os.makedirs(app.config[folder_key], exist_ok=True)

    _configure_logging(app)
    csrf.init_app(app)
    init_db(app.config["SQLALCHEMY_DATABASE_URI"], seed_defaults=not app.config.get("TESTING", False))

    register_blueprints(app)

    @app.teardown_appcontext
    def shutdown_session(exception=None):
        db.remove_session()

    @app.errorhandler(413)
    def file_too_large(err):
        max_mb = round(app.config.get("MAX_CONTENT_LENGTH", 50 * 1024 * 1024) / (1024 * 1024))
        msg = f"Ukuran file melebihi batas maksimum ({max_mb} MB). Silakan perkecil file atau ubah batas di Settings."
        if request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.is_json:
            return jsonify({"ok": False, "error": msg}), 413
        return render_template("error.html", title="File Terlalu Besar", message=msg, hint="Periksa ukuran file atau atur batas unggahan pada halaman Settings."), 413

    @app.errorhandler(CSRFError)
    def handle_csrf_error(err):
        msg = "Sesi formulir telah kedaluwarsa atau token CSRF tidak valid. Silakan muat ulang halaman dan coba lagi."
        if request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.is_json:
            return jsonify({"ok": False, "error": msg}), 400
        return render_template("error.html", title="Validasi Keamanan Formulir", message=msg, hint="Muat ulang halaman sebelum mengirim ulang formulir."), 400

    @app.errorhandler(404)
    def not_found(err):
        return render_template("error.html", title="Halaman Tidak Ditemukan", message="Data atau halaman yang Anda minta tidak tersedia.", hint="Kembali ke Dashboard atau periksa riwayat konversi."), 404

    @app.errorhandler(500)
    def internal_error(err):
        app.logger.exception("Unhandled server error: %s", err)
        return render_template("error.html", title="Terjadi Kesalahan Pemrosesan", message="Sistem mengalami kendala saat memproses permintaan Anda. Detail teknis telah dicatat pada log server.", hint="Periksa format file sumber atau coba kembali beberapa saat lagi."), 500

    @app.template_filter("format_idr")
    def format_idr(value):
        if value is None or value == "":
            return ""
        try:
            num = float(value)
            return f"{num:,.2f}"
        except (ValueError, TypeError):
            return str(value)

    return app


if __name__ == "__main__":
    import socket

    application = create_app()
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "5000"))
    try:
        lan_ip = socket.gethostbyname(socket.gethostname())
    except OSError:
        lan_ip = "127.0.0.1"
    print(f" * Lokal : http://127.0.0.1:{port}")
    print(f" * LAN   : http://{lan_ip}:{port}")
    application.run(host=host, port=port, debug=False)
