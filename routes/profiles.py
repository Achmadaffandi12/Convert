import os
from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from werkzeug.utils import secure_filename

from config import TARGET_FIELDS
from database.db import db
from modules.file_reader import FileReadError, read_statement_file
from modules.header_detector import detect_headers_in_sheet
from modules.header_normalizer import DEFAULT_HEADER_DICTIONARY
from modules.profile_manager import (
    create_profile,
    delete_profile,
    duplicate_profile,
    get_profile,
    list_profiles,
    match_profiles_for_sheet,
    update_profile,
)

profiles_bp = Blueprint("profiles", __name__)


@profiles_bp.route("/profiles")
def profiles_list():
    profiles = list_profiles(active_only=False)
    return render_template("profiles.html", profiles=profiles, target_fields=TARGET_FIELDS, test_result=None)


@profiles_bp.route("/profiles/new", methods=["POST"])
def create_new_profile():
    bank_name = request.form.get("bank_name", "").strip()
    profile_name = request.form.get("profile_name", "").strip()
    description = request.form.get("description", "").strip()
    date_format = request.form.get("date_format", "auto")
    amount_format = request.form.get("amount_format", "auto")
    sheet_name = request.form.get("sheet_name", "").strip()
    dc_mode = request.form.get("dc_mode", "db_cr_column")
    is_default = request.form.get("is_default") == "on"

    dc_rules = {"mode": dc_mode}
    if dc_mode == "signed_amount":
        dc_rules.update({"negative_is": "DB", "positive_is": "CR"})

    header_cfg = {
        "headers": DEFAULT_HEADER_DICTIONARY,
        "header_detection": {
            "mode": "automatic",
            "allow_repeated_headers": True,
            "case_sensitive": False,
            "trim_whitespace": True,
        },
    }
    prof, err = create_profile(
        {
            "bank_name": bank_name,
            "profile_name": profile_name,
            "description": description,
            "header_mapping": header_cfg,
            "date_format": date_format,
            "amount_format": amount_format,
            "debit_credit_rules": dc_rules,
            "sheet_name": sheet_name,
            "is_default": is_default,
            "is_active": True,
        }
    )
    if err:
        flash(err, "danger")
        return redirect(url_for("profiles.profiles_list"))
    flash(f"Profil '{prof.profile_name}' dibuat. Anda dapat menyesuaikan daftar header di Header Configuration.", "success")
    return redirect(url_for("mapping.header_configuration", profile_id=prof.id))


@profiles_bp.route("/profiles/<int:profile_id>/duplicate", methods=["POST"])
def duplicate_profile_route(profile_id: int):
    copy_prof = duplicate_profile(profile_id)
    if not copy_prof:
        flash("Profil tidak ditemukan.", "danger")
    else:
        flash(f"Profil berhasil diduplikasi menjadi '{copy_prof.profile_name}'.", "success")
    return redirect(url_for("profiles.profiles_list"))


@profiles_bp.route("/profiles/<int:profile_id>/toggle", methods=["POST"])
def toggle_profile_route(profile_id: int):
    prof = get_profile(profile_id)
    if not prof:
        flash("Profil tidak ditemukan.", "danger")
    else:
        update_profile(profile_id, {"is_active": not prof.is_active})
        status_txt = "diaktifkan" if prof.is_active else "dinonaktifkan"
        flash(f"Profil '{prof.profile_name}' berhasil {status_txt}.", "success")
    return redirect(url_for("profiles.profiles_list"))


@profiles_bp.route("/profiles/<int:profile_id>/set-default", methods=["POST"])
def set_default_profile_route(profile_id: int):
    prof = get_profile(profile_id)
    if not prof:
        flash("Profil tidak ditemukan.", "danger")
    else:
        update_profile(profile_id, {"is_default": True, "is_active": True})
        flash(f"Profil '{prof.profile_name}' diatur sebagai default.", "success")
    return redirect(url_for("profiles.profiles_list"))


@profiles_bp.route("/profiles/<int:profile_id>/delete", methods=["POST"])
def delete_profile_route(profile_id: int):
    if delete_profile(profile_id):
        flash("Profil bank berhasil dihapus.", "success")
    else:
        flash("Profil tidak ditemukan.", "danger")
    return redirect(url_for("profiles.profiles_list"))


@profiles_bp.route("/profiles/<int:profile_id>/test", methods=["POST"])
def test_profile_route(profile_id: int):
    prof = get_profile(profile_id)
    if not prof:
        flash("Profil tidak ditemukan.", "danger")
        return redirect(url_for("profiles.profiles_list"))

    fobj = request.files.get("sample_file")
    if not fobj or not fobj.filename:
        flash("Silakan pilih file contoh untuk menguji profil.", "warning")
        return redirect(url_for("profiles.profiles_list"))

    ext = os.path.splitext(fobj.filename)[1].lower().lstrip(".")
    if ext not in current_app.config["ALLOWED_EXTENSIONS"]:
        flash("Format file uji tidak didukung. Gunakan .xlsx, .xls, atau .csv.", "danger")
        return redirect(url_for("profiles.profiles_list"))

    temp_dir = os.path.join(current_app.config["UPLOAD_FOLDER"], "_profile_tests")
    os.makedirs(temp_dir, exist_ok=True)
    temp_path = os.path.join(temp_dir, secure_filename(fobj.filename))
    fobj.save(temp_path)

    try:
        sheets = read_statement_file(temp_path)
        sheet_reports = []
        cfg = prof.get_header_config()
        det_opts = cfg.get("header_detection", {})
        for s in sheets:
            match_res = match_profiles_for_sheet(s, [prof])[0]
            detected = detect_headers_in_sheet(
                s,
                header_configs=cfg.get("headers"),
                case_sensitive=bool(det_opts.get("case_sensitive", False)),
                trim_whitespace=bool(det_opts.get("trim_whitespace", True)),
                allow_repeated_headers=bool(det_opts.get("allow_repeated_headers", True)),
            )
            sheet_reports.append(
                {
                    "sheet_name": s.name,
                    "match": match_res,
                    "headers": [h.to_summary_dict() for h in detected],
                }
            )
        profiles = list_profiles(active_only=False)
        return render_template(
            "profiles.html",
            profiles=profiles,
            target_fields=TARGET_FIELDS,
            test_result={"profile": prof, "filename": fobj.filename, "sheets": sheet_reports},
        )
    except FileReadError as exc:
        flash(f"Gagal membaca file uji: {exc}", "danger")
        return redirect(url_for("profiles.profiles_list"))
    finally:
        if os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except OSError:
                pass
