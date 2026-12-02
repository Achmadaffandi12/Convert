import json
import os

from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from werkzeug.utils import secure_filename

from config import TARGET_FIELDS
from database.db import ConversionHistory, db
from modules.column_mapper import extract_unique_source_columns
from modules.file_reader import read_statement_file
from modules.header_detector import detect_headers_in_sheet
from modules.header_normalizer import DEFAULT_HEADER_DICTIONARY
from modules.profile_manager import create_profile, get_profile, list_profiles, update_profile
from modules.transaction_processor import process_statement_file

mapping_bp = Blueprint("mapping", __name__)


def _load_manifest(batch_uuid: str) -> dict | None:
    path = os.path.join(current_app.config["UPLOAD_FOLDER"], secure_filename(batch_uuid), "manifest.json")
    if not os.path.exists(path):
        return None
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


@mapping_bp.route("/header-configuration", methods=["GET", "POST"])
def header_configuration():
    profiles = list_profiles(active_only=False)
    profile_id = request.args.get("profile_id", type=int) or request.form.get("profile_id", type=int)

    selected_profile = get_profile(profile_id) if profile_id else (profiles[0] if profiles else None)

    if request.method == "POST":
        action = request.form.get("action", "save_existing")
        bank_name = request.form.get("bank_name", "").strip()
        profile_name = request.form.get("profile_name", "").strip()
        description = request.form.get("description", "").strip()
        date_format = request.form.get("date_format", "auto")
        amount_format = request.form.get("amount_format", "auto")
        sheet_name = request.form.get("sheet_name", "").strip()
        dc_mode = request.form.get("dc_mode", "db_cr_column")
        case_sensitive = request.form.get("case_sensitive") == "on"
        trim_whitespace = request.form.get("trim_whitespace", "on") == "on"
        allow_repeated = request.form.get("allow_repeated_headers", "on") == "on"

        source_names = request.form.getlist("source_name[]")
        target_names = request.form.getlist("target_name[]")
        aliases_list = request.form.getlist("aliases[]")
        required_flags = request.form.getlist("required_idx[]")
        enabled_flags = request.form.getlist("enabled_idx[]")

        headers = []
        for idx in range(len(source_names)):
            src = source_names[idx].strip()
            tgt = target_names[idx].strip() if idx < len(target_names) else ""
            if not src or not tgt:
                continue
            alias_str = aliases_list[idx] if idx < len(aliases_list) else ""
            aliases = [a.strip() for a in alias_str.split(",") if a.strip()]
            headers.append(
                {
                    "source_name": src,
                    "target_name": tgt,
                    "required": str(idx) in required_flags,
                    "enabled": str(idx) in enabled_flags,
                    "aliases": aliases,
                }
            )

        header_cfg = {
            "headers": headers,
            "header_detection": {
                "mode": "automatic",
                "allow_repeated_headers": allow_repeated,
                "case_sensitive": case_sensitive,
                "trim_whitespace": trim_whitespace,
            },
        }
        dc_rules = {"mode": dc_mode}
        if dc_mode == "signed_amount":
            dc_rules.update({"negative_is": "DB", "positive_is": "CR"})

        payload = {
            "bank_name": bank_name,
            "profile_name": profile_name,
            "description": description,
            "header_mapping": header_cfg,
            "date_format": date_format,
            "amount_format": amount_format,
            "debit_credit_rules": dc_rules,
            "sheet_name": sheet_name,
        }

        if action == "save_as_new" or not selected_profile:
            prof, err = create_profile(payload)
            if err:
                flash(err, "danger")
                return redirect(url_for("mapping.header_configuration", profile_id=profile_id))
            flash(f"Profil baru '{prof.profile_name}' berhasil disimpan.", "success")
            return redirect(url_for("mapping.header_configuration", profile_id=prof.id))
        else:
            prof, err = update_profile(selected_profile.id, payload)
            if err:
                flash(err, "danger")
                return redirect(url_for("mapping.header_configuration", profile_id=selected_profile.id))
            flash(f"Konfigurasi header profil '{prof.profile_name}' berhasil diperbarui.", "success")
            return redirect(url_for("mapping.header_configuration", profile_id=prof.id))

    current_headers = (
        selected_profile.get_header_config().get("headers", [])
        if selected_profile
        else DEFAULT_HEADER_DICTIONARY
    )
    detection_opts = (
        selected_profile.get_header_config().get("header_detection", {})
        if selected_profile
        else {"mode": "automatic", "allow_repeated_headers": True, "case_sensitive": False, "trim_whitespace": True}
    )

    return render_template(
        "header_configuration.html",
        profiles=profiles,
        selected_profile=selected_profile,
        current_headers=current_headers,
        detection_opts=detection_opts,
        target_fields=TARGET_FIELDS,
    )


@mapping_bp.route("/mapping/<batch_uuid>", methods=["GET", "POST"])
def manual_mapping(batch_uuid):
    manifest = _load_manifest(batch_uuid)
    if not manifest:
        flash("Sesi mapping tidak ditemukan.", "warning")
        return redirect(url_for("upload.upload_page"))

    selections = manifest.get("selections", {})
    profiles = list_profiles(active_only=True)
    conversion_id_param = request.args.get("conversion_id", type=int) or request.form.get("conversion_id", type=int)

    if request.method == "POST":
        # Collect manual source -> target overrides
        src_cols = request.form.getlist("source_header[]")
        tgt_cols = request.form.getlist("target_header[]")
        req_cols = set(request.form.getlist("required_col[]"))
        alias_cols = request.form.getlist("aliases_col[]")

        overrides: dict[str, str] = {}
        profile_headers = []
        for idx, src in enumerate(src_cols):
            src_clean = src.strip()
            tgt = tgt_cols[idx].strip() if idx < len(tgt_cols) else ""
            if not src_clean:
                continue
            if tgt:
                overrides[src_clean] = tgt
                if tgt != "__IGNORE__":
                    alias_raw = alias_cols[idx] if idx < len(alias_cols) else ""
                    aliases = [a.strip() for a in alias_raw.split(",") if a.strip()]
                    profile_headers.append(
                        {
                            "source_name": src_clean,
                            "target_name": tgt,
                            "required": str(idx) in req_cols,
                            "enabled": True,
                            "aliases": aliases,
                        }
                    )

        # Validate required Core mappings: Posting Date, Transaction Description, and Amount or Debit/Credit
        mapped_targets = {v for v in overrides.values() if v != "__IGNORE__"}
        has_date = "Posting Date" in mapped_targets
        has_desc = "Transaction Description" in mapped_targets
        has_amt = any(t in mapped_targets for t in ("Amount", "Debit Amount", "Credit Amount"))
        if not (has_date and has_desc and has_amt):
            flash("Mapping wajib minimal mencakup Posting Date, Transaction Description, dan Amount (atau Debit/Credit Amount).", "danger")
            return redirect(url_for("mapping.manual_mapping", batch_uuid=batch_uuid, conversion_id=conversion_id_param or ""))

        profile_id_to_use = request.form.get("profile_id", type=int)
        save_new_profile = request.form.get("save_as_profile") == "on"
        new_bank_name = request.form.get("new_bank_name", "").strip()
        new_profile_name = request.form.get("new_profile_name", "").strip()
        date_fmt = request.form.get("date_format", "auto")
        amt_fmt = request.form.get("amount_format", "auto")

        if save_new_profile and new_bank_name and new_profile_name:
            has_split = ("Debit Amount" in mapped_targets) or ("Credit Amount" in mapped_targets)
            dc_mode = "split_columns" if has_split else ("db_cr_column" if "DB/CR" in mapped_targets else "auto")
            new_prof, err = create_profile(
                {
                    "bank_name": new_bank_name,
                    "profile_name": new_profile_name,
                    "description": "Dibuat dari Manual Column Mapping",
                    "header_mapping": {
                        "headers": profile_headers,
                        "header_detection": {"mode": "automatic", "allow_repeated_headers": True, "case_sensitive": False, "trim_whitespace": True},
                    },
                    "date_format": date_fmt,
                    "amount_format": amt_fmt,
                    "debit_credit_rules": {"mode": dc_mode},
                    "is_active": True,
                }
            )
            if err:
                flash(f"Mapping tetap dijalankan, namun gagal menyimpan profil: {err}", "warning")
            else:
                profile_id_to_use = new_prof.id
                flash(f"Profil bank '{new_prof.profile_name}' berhasil disimpan.", "success")

        conversion_ids = []
        for f_info in manifest["files"]:
            f_idx = f_info["file_index"]
            sel = selections.get(str(f_idx), {})
            chosen_sheets = sel.get("sheets") or [w["name"] for w in f_info["worksheets"]]
            conv = process_statement_file(
                filepath=f_info["stored_filepath"],
                source_filename=f_info["original_filename"],
                selected_sheets=chosen_sheets,
                profile_id=profile_id_to_use or sel.get("profile_id"),
                bank_name_override=new_bank_name or sel.get("bank_name") or None,
                date_format_override=date_fmt if date_fmt != "auto" else sel.get("date_format", "auto"),
                amount_format_override=amt_fmt if amt_fmt != "auto" else sel.get("amount_format", "auto"),
                manual_source_overrides=overrides,
                existing_conversion_id=conversion_id_param if len(manifest["files"]) == 1 else None,
                batch_uuid=batch_uuid,
            )
            conversion_ids.append(conv.id)

        return redirect(url_for("preview.preview_conversion", conversion_id=conversion_ids[0]))

    # GET: inspect first file's selected worksheets to extract unique source columns + sample rows
    file_mapping_data = []
    for f_info in manifest["files"]:
        f_idx = f_info["file_index"]
        sel = selections.get(str(f_idx), {})
        chosen_sheets = set(sel.get("sheets") or [w["name"] for w in f_info["worksheets"]])
        pid = sel.get("profile_id")
        prof = get_profile(pid) if pid else None
        hdr_cfg = prof.get_header_config().get("headers") if prof else None

        sheets = read_statement_file(f_info["stored_filepath"])
        extracted_cols = []
        fallback_rows = []
        for s in sheets:
            if s.name not in chosen_sheets:
                continue
            detected = detect_headers_in_sheet(s, header_configs=hdr_cfg)
            cols = extract_unique_source_columns(s, detected)
            extracted_cols.extend(cols)
            if not cols:
                # Fallback: grab first non-empty row with >=2 cells so user can manually map even unrecognized sheets!
                for r in s.rows:
                    if len(r.non_empty_cells()) >= 2:
                        for c in r.non_empty_cells():
                            fallback_rows.append(
                                {
                                    "source_header": c.display_value,
                                    "col_letter": c.col_letter,
                                    "target_name": "",
                                    "required": False,
                                    "samples": [],
                                }
                            )
                        break

        file_mapping_data.append(
            {
                "file": f_info,
                "columns": extracted_cols or fallback_rows,
                "used_fallback": len(extracted_cols) == 0,
                "selection": sel,
            }
        )

    return render_template(
        "mapping.html",
        batch_uuid=batch_uuid,
        manifest=manifest,
        file_mapping_data=file_mapping_data,
        target_fields=TARGET_FIELDS,
        profiles=profiles,
        conversion_id=conversion_id_param,
    )
