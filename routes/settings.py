import os
import shutil
import time

from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for

from database.db import AppSetting, BankProfile, ConversionHistory, db

settings_bp = Blueprint("settings", __name__)


def _dir_size_mb(path: str) -> float:
    total = 0
    if not os.path.exists(path):
        return 0.0
    for root, _, files in os.walk(path):
        for f in files:
            fp = os.path.join(root, f)
            try:
                total += os.path.getsize(fp)
            except OSError:
                pass
    return round(total / (1024 * 1024), 2)


@settings_bp.route("/settings", methods=["GET", "POST"])
def settings_page():
    session = db.session

    if request.method == "POST":
        action = request.form.get("action", "save_settings")
        if action == "cleanup_temp":
            retention_setting = session.query(AppSetting).filter_by(setting_key="file_retention_days").first()
            days = int(retention_setting.setting_value) if retention_setting and retention_setting.setting_value.isdigit() else 30
            cutoff = time.time() - (days * 86400)
            removed = 0
            for folder_key in ("UPLOAD_FOLDER", "EXPORT_FOLDER"):
                folder = current_app.config[folder_key]
                for entry in os.listdir(folder):
                    full_path = os.path.join(folder, entry)
                    try:
                        if os.path.getmtime(full_path) < cutoff:
                            if os.path.isdir(full_path):
                                shutil.rmtree(full_path, ignore_errors=True)
                            else:
                                os.remove(full_path)
                            removed += 1
                    except OSError:
                        pass
            flash(f"Pembersihan file kedaluwarsa selesai ({removed} item dihapus berdasarkan retensi {days} hari).", "success")
            return redirect(url_for("settings.settings_page"))

        if action == "purge_uploads":
            folder = current_app.config["UPLOAD_FOLDER"]
            removed = 0
            for entry in os.listdir(folder):
                full_path = os.path.join(folder, entry)
                try:
                    if os.path.isdir(full_path):
                        shutil.rmtree(full_path, ignore_errors=True)
                    else:
                        os.remove(full_path)
                    removed += 1
                except OSError:
                    pass
            flash(f"Seluruh folder file unggahan sementara dibersihkan ({removed} item dihapus).", "success")
            return redirect(url_for("settings.settings_page"))

        # Save settings
        keys = [
            "file_retention_days",
            "max_upload_size_mb",
            "auto_cleanup_uploads",
            "default_date_format",
            "default_amount_format",
            "require_review_warning",
            "multi_user_auth_enabled",
        ]
        for k in keys:
            val = request.form.get(k)
            if k in ("auto_cleanup_uploads", "require_review_warning", "multi_user_auth_enabled"):
                val = "true" if val == "on" else "false"
            setting = session.query(AppSetting).filter_by(setting_key=k).first()
            if setting and val is not None:
                setting.setting_value = str(val).strip()
        session.commit()
        flash("Pengaturan aplikasi berhasil disimpan.", "success")
        return redirect(url_for("settings.settings_page"))

    settings_rows = session.query(AppSetting).order_by(AppSetting.id.asc()).all()
    settings_map = {s.setting_key: s.setting_value for s in settings_rows}

    system_info = {
        "upload_size_mb": _dir_size_mb(current_app.config["UPLOAD_FOLDER"]),
        "export_size_mb": _dir_size_mb(current_app.config["EXPORT_FOLDER"]),
        "total_profiles": session.query(BankProfile).count(),
        "total_conversions": session.query(ConversionHistory).count(),
        "db_uri": current_app.config["SQLALCHEMY_DATABASE_URI"].split("///")[-1],
    }

    return render_template("settings.html", settings_map=settings_map, system_info=system_info)
