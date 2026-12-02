import json
import os
import uuid

from flask import Blueprint, current_app, flash, jsonify, redirect, render_template, request, url_for
from werkzeug.utils import secure_filename

from database.db import AppSetting, BankProfile, db
from modules.file_reader import FileReadError, get_workbook_summary, read_statement_file
from modules.profile_manager import list_profiles, match_profiles_for_sheet
from modules.transaction_processor import process_statement_file

upload_bp = Blueprint("upload", __name__)


def _allowed_file(filename: str) -> bool:
    if "." not in filename:
        return False
    ext = filename.rsplit(".", 1)[1].lower()
    return ext in current_app.config["ALLOWED_EXTENSIONS"]


def _manifest_path(batch_uuid: str) -> str:
    safe_uuid = secure_filename(batch_uuid)
    return os.path.join(current_app.config["UPLOAD_FOLDER"], safe_uuid, "manifest.json")


def _load_manifest(batch_uuid: str) -> dict | None:
    path = _manifest_path(batch_uuid)
    if not os.path.exists(path):
        return None
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _save_manifest(batch_uuid: str, data: dict):
    path = _manifest_path(batch_uuid)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)


@upload_bp.route("/upload", methods=["GET", "POST"])
def upload_page():
    profiles = list_profiles(active_only=True)
    max_mb_setting = db.session.query(AppSetting).filter_by(setting_key="max_upload_size_mb").first()
    max_mb = int(max_mb_setting.setting_value) if max_mb_setting and max_mb_setting.setting_value.isdigit() else 50

    if request.method == "GET":
        return render_template("upload.html", profiles=profiles, max_mb=max_mb)

    files = request.files.getlist("files")
    valid_files = [f for f in files if f and f.filename]

    if not valid_files:
        msg = "Silakan pilih minimal satu file bank statement (.xlsx, .xls, atau .csv)."
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return jsonify({"ok": False, "error": msg}), 400
        flash(msg, "danger")
        return redirect(url_for("upload.upload_page"))

    selected_profile_id = request.form.get("profile_id", type=int)
    batch_uuid = str(uuid.uuid4())
    batch_dir = os.path.join(current_app.config["UPLOAD_FOLDER"], batch_uuid)
    os.makedirs(batch_dir, exist_ok=True)

    manifest_files = []
    errors = []

    for idx, fobj in enumerate(valid_files):
        orig_name = fobj.filename
        if not _allowed_file(orig_name):
            errors.append(f"'{orig_name}': Format file tidak didukung. Gunakan .xlsx, .xls, atau .csv.")
            continue

        safe_name = secure_filename(orig_name) or f"statement_{idx}.xlsx"
        stored_name = f"{idx+1:02d}_{safe_name}"
        stored_path = os.path.join(batch_dir, stored_name)
        fobj.save(stored_path)

        file_size = os.path.getsize(stored_path)
        if file_size == 0:
            errors.append(f"'{orig_name}': File kosong (0 bytes).")
            os.remove(stored_path)
            continue

        if file_size > max_mb * 1024 * 1024:
            errors.append(f"'{orig_name}': Melebihi batas ukuran file {max_mb} MB.")
            os.remove(stored_path)
            continue

        try:
            sheet_summaries = get_workbook_summary(stored_path)
            sheets_raw = read_statement_file(stored_path)
        except FileReadError as exc:
            errors.append(f"'{orig_name}': {exc}")
            continue
        except Exception:
            current_app.logger.exception("Failed reading uploaded file %s", orig_name)
            errors.append(f"'{orig_name}': File rusak atau tidak dapat dibaca.")
            continue

        # Run automatic profile recognition against first non-empty sheet (or best sheet)
        profile_matches = []
        for s in sheets_raw:
            if s.max_row > 0:
                matches = match_profiles_for_sheet(s, profiles)
                profile_matches = matches
                if matches and matches[0]["is_confident"]:
                    break

        manifest_files.append(
            {
                "file_index": idx,
                "original_filename": orig_name,
                "stored_filepath": stored_path,
                "file_size": file_size,
                "worksheets": sheet_summaries,
                "profile_matches": profile_matches[:5],
            }
        )

    if not manifest_files:
        error_text = " ".join(errors) or "Tidak ada file valid yang berhasil diunggah."
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return jsonify({"ok": False, "error": error_text}), 400
        flash(error_text, "danger")
        return redirect(url_for("upload.upload_page"))

    manifest = {
        "batch_uuid": batch_uuid,
        "selected_profile_id": selected_profile_id,
        "files": manifest_files,
        "warnings": errors,
    }
    _save_manifest(batch_uuid, manifest)

    next_url = url_for("upload.worksheet_selection", batch_uuid=batch_uuid)
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return jsonify({"ok": True, "redirect_url": next_url, "warnings": errors})
    if errors:
        flash("Sebagian file bermasalah: " + " | ".join(errors), "warning")
    return redirect(next_url)


@upload_bp.route("/worksheet-selection/<batch_uuid>", methods=["GET", "POST"])
def worksheet_selection(batch_uuid):
    manifest = _load_manifest(batch_uuid)
    if not manifest:
        flash("Sesi unggahan tidak ditemukan atau sudah kedaluwarsa.", "warning")
        return redirect(url_for("upload.upload_page"))

    profiles = list_profiles(active_only=True)

    if request.method == "GET":
        return render_template("worksheet_selection.html", manifest=manifest, profiles=profiles)

    action = request.form.get("action", "process")
    selected_map: dict[int, list[str]] = {}
    profile_map: dict[int, int | None] = {}
    date_fmt_map: dict[int, str] = {}
    amt_fmt_map: dict[int, str] = {}
    bank_name_map: dict[int, str] = {}

    for f_info in manifest["files"]:
        f_idx = f_info["file_index"]
        chosen_sheets = request.form.getlist(f"sheets_{f_idx}")
        if not chosen_sheets:
            flash(f"Pilih minimal satu worksheet untuk file '{f_info['original_filename']}'.", "danger")
            return redirect(url_for("upload.worksheet_selection", batch_uuid=batch_uuid))
        selected_map[f_idx] = chosen_sheets
        pid = request.form.get(f"profile_{f_idx}", type=int)
        profile_map[f_idx] = pid
        date_fmt_map[f_idx] = request.form.get(f"date_format_{f_idx}", "auto")
        amt_fmt_map[f_idx] = request.form.get(f"amount_format_{f_idx}", "auto")
        bank_name_map[f_idx] = request.form.get(f"bank_name_{f_idx}", "").strip()

    # Persist user's worksheet & profile decisions back into manifest
    manifest["selections"] = {
        str(k): {
            "sheets": selected_map[k],
            "profile_id": profile_map[k],
            "date_format": date_fmt_map[k],
            "amount_format": amt_fmt_map[k],
            "bank_name": bank_name_map[k],
        }
        for k in selected_map
    }
    _save_manifest(batch_uuid, manifest)

    if action == "manual_mapping":
        return redirect(url_for("mapping.manual_mapping", batch_uuid=batch_uuid))

    conversion_ids = []
    for f_info in manifest["files"]:
        f_idx = f_info["file_index"]
        try:
            conv = process_statement_file(
                filepath=f_info["stored_filepath"],
                source_filename=f_info["original_filename"],
                selected_sheets=selected_map[f_idx],
                profile_id=profile_map[f_idx],
                bank_name_override=bank_name_map[f_idx] or None,
                date_format_override=date_fmt_map[f_idx],
                amount_format_override=amt_fmt_map[f_idx],
                batch_uuid=batch_uuid,
            )
            conversion_ids.append(conv.id)
        except Exception as exc:
            current_app.logger.exception("Processing failed for %s", f_info["original_filename"])
            flash(f"Gagal memproses '{f_info['original_filename']}': {exc}", "danger")
            return redirect(url_for("upload.worksheet_selection", batch_uuid=batch_uuid))

    if len(conversion_ids) == 1:
        return redirect(url_for("preview.preview_conversion", conversion_id=conversion_ids[0]))
    flash(f"{len(conversion_ids)} file berhasil diproses.", "success")
    return redirect(url_for("preview.preview_conversion", conversion_id=conversion_ids[0]))
