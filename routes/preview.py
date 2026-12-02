import json
import math
import os

from flask import Blueprint, current_app, flash, redirect, render_template, request, send_file, url_for

from database.db import AppSetting, ConversionHistory, ConversionRow, TransactionAudit, db
from modules.data_cleaner import build_description_split_columns, resolve_display_db_cr
from modules.excel_exporter import export_to_csv, export_to_excel, export_validation_report
from modules.transaction_processor import process_statement_file

preview_bp = Blueprint("preview", __name__)


@preview_bp.route("/preview/<int:conversion_id>")
def preview_conversion(conversion_id: int):
    session = db.session
    conversion = session.get(ConversionHistory, conversion_id)
    if not conversion:
        flash("Hasil konversi tidak ditemukan.", "danger")
        return redirect(url_for("history.history_list"))

    # Batch siblings (if multiple files uploaded together)
    batch_siblings = (
        session.query(ConversionHistory)
        .filter_by(batch_uuid=conversion.batch_uuid)
        .order_by(ConversionHistory.id.asc())
        .all()
    )

    q = request.args.get("q", "").strip()
    db_cr_filter = request.args.get("db_cr", "").strip().upper()
    status_filter = request.args.get("status", "").strip()
    date_filter = request.args.get("date", "").strip()
    split_desc_param = request.args.get("split_desc", "auto").strip().lower()
    dbcr_fmt = request.args.get("dbcr_fmt", "raw").strip().lower()
    if dbcr_fmt not in ("standard", "raw"):
        dbcr_fmt = "raw"
    delim = request.args.get("delim", "|") or "|"
    page = max(request.args.get("page", 1, type=int), 1)
    per_page = 50

    rows_query = session.query(ConversionRow).filter(ConversionRow.conversion_id == conversion.id)
    if q:
        like_pat = f"%{q}%"
        rows_query = rows_query.filter(
            (ConversionRow.transaction_description.ilike(like_pat))
            | (ConversionRow.journal.ilike(like_pat))
            | (ConversionRow.branch.ilike(like_pat))
        )
    if db_cr_filter in ("DB", "CR"):
        rows_query = rows_query.filter(ConversionRow.db_cr == db_cr_filter)
    elif db_cr_filter == "UNKNOWN":
        rows_query = rows_query.filter((ConversionRow.db_cr == "") | (ConversionRow.db_cr == None))  # noqa: E711
    if status_filter in ("Valid", "Warning", "Error"):
        rows_query = rows_query.filter(ConversionRow.validation_status == status_filter)
    if date_filter:
        rows_query = rows_query.filter(ConversionRow.posting_date == date_filter)

    total_filtered = rows_query.count()
    total_pages = max(math.ceil(total_filtered / per_page), 1)
    page = min(page, total_pages)
    rows = (
        rows_query.order_by(ConversionRow.row_order.asc())
        .offset((page - 1) * per_page)
        .limit(per_page)
        .all()
    )

    # Audit map per conversion_row_id
    row_ids = [r.id for r in rows]
    audit_map = {}
    if row_ids:
        audits = session.query(TransactionAudit).filter(TransactionAudit.conversion_row_id.in_(row_ids)).all()
        audit_map = {a.conversion_row_id: a for a in audits}

    # Review items: Warning/Error rows + non-transaction/unrecognized audits for Manual Review panel
    review_rows = (
        session.query(ConversionRow)
        .filter(
            ConversionRow.conversion_id == conversion.id,
            ConversionRow.validation_status.in_(["Warning", "Error"]),
        )
        .order_by(ConversionRow.row_order.asc())
        .all()
    )
    review_audits = {}
    if review_rows:
        r_ids = [r.id for r in review_rows]
        for a in session.query(TransactionAudit).filter(TransactionAudit.conversion_row_id.in_(r_ids)).all():
            review_audits[a.conversion_row_id] = a

    # Also expose non-transaction / skipped rows from audit for transparency
    skipped_audits = (
        session.query(TransactionAudit)
        .filter(
            TransactionAudit.conversion_id == conversion.id,
            TransactionAudit.conversion_row_id == None,  # noqa: E711
        )
        .order_by(TransactionAudit.source_sheet.asc(), TransactionAudit.source_row.asc())
        .limit(100)
        .all()
    )

    warn_setting = session.query(AppSetting).filter_by(setting_key="require_review_warning").first()
    require_review_warning = not warn_setting or warn_setting.setting_value.lower() == "true"

    # Compute pipe-delimited & date-number description splits across conversion
    all_included = (
        session.query(ConversionRow)
        .filter(ConversionRow.conversion_id == conversion.id, ConversionRow.is_included == True)  # noqa: E712
        .all()
    )
    all_split_headers, all_split_map = build_description_split_columns(all_included, delimiter=delim)
    has_delim = len(all_split_headers) > 0
    if split_desc_param == "0":
        use_split = False
        split_headers = []
        row_splits = {}
    elif split_desc_param == "1":
        use_split = has_delim
        split_headers = all_split_headers
        row_splits = {r.id: all_split_map.get(r.id, [""] * len(split_headers)) for r in rows}
    else:
        use_split = has_delim
        split_headers = all_split_headers if use_split else []
        row_splits = {r.id: all_split_map.get(r.id, [""] * len(split_headers)) for r in rows} if use_split else {}

    split_count = len(split_headers)
    display_dbcr_map = {
        r.id: resolve_display_db_cr(r, audit_map.get(r.id), dbcr_fmt=dbcr_fmt)
        for r in rows
    }

    return render_template(
        "preview.html",
        conversion=conversion,
        batch_siblings=batch_siblings,
        details=conversion.details,
        rows=rows,
        audit_map=audit_map,
        review_rows=review_rows,
        review_audits=review_audits,
        skipped_audits=skipped_audits,
        q=q,
        db_cr_filter=db_cr_filter,
        status_filter=status_filter,
        date_filter=date_filter,
        page=page,
        total_pages=total_pages,
        total_filtered=total_filtered,
        require_review_warning=require_review_warning,
        has_delim=has_delim,
        use_split=use_split,
        split_headers=split_headers,
        split_count=split_count,
        split_desc_param="1" if use_split else "0",
        delim=delim,
        row_splits=row_splits,
        dbcr_fmt=dbcr_fmt,
        display_dbcr_map=display_dbcr_map,
    )


@preview_bp.route("/preview/<int:conversion_id>/reprocess", methods=["POST"])
def reprocess_conversion(conversion_id: int):
    session = db.session
    conversion = session.get(ConversionHistory, conversion_id)
    if not conversion:
        flash("Data konversi tidak ditemukan.", "danger")
        return redirect(url_for("history.history_list"))

    date_format = request.form.get("date_format") or conversion.date_format_used or "auto"
    amount_format = request.form.get("amount_format") or conversion.amount_format_used or "auto"
    bank_name = request.form.get("bank_name", "").strip() or conversion.bank_name

    # Collect manual review overrides
    forced_headers: dict[str, list[int]] = {}
    ignored_data: dict[str, list[int]] = {}
    included_data: dict[str, list[int]] = {}

    for sheet_row in request.form.getlist("confirm_header[]"):
        if "::" in sheet_row:
            sh, r = sheet_row.rsplit("::", 1)
            if r.isdigit():
                forced_headers.setdefault(sh, []).append(int(r))

    for sheet_row in request.form.getlist("ignore_row[]"):
        if "::" in sheet_row:
            sh, r = sheet_row.rsplit("::", 1)
            if r.isdigit():
                ignored_data.setdefault(sh, []).append(int(r))

    for sheet_row in request.form.getlist("include_row[]"):
        if "::" in sheet_row:
            sh, r = sheet_row.rsplit("::", 1)
            if r.isdigit():
                included_data.setdefault(sh, []).append(int(r))

    selected_sheets = json.loads(conversion.selected_worksheets or "[]")
    try:
        process_statement_file(
            filepath=conversion.stored_filepath,
            source_filename=conversion.source_filename,
            selected_sheets=selected_sheets,
            profile_id=conversion.profile_id,
            bank_name_override=bank_name,
            date_format_override=date_format,
            amount_format_override=amount_format,
            forced_header_rows=forced_headers,
            ignored_data_rows=ignored_data,
            included_data_rows=included_data,
            existing_conversion_id=conversion.id,
            batch_uuid=conversion.batch_uuid,
        )
        flash("Pemrosesan ulang berhasil dijalankan dengan pengaturan terbaru.", "success")
    except Exception as exc:
        current_app.logger.exception("Failed reprocessing conversion %s", conversion_id)
        flash(f"Gagal memproses ulang: {exc}", "danger")

    return redirect(url_for("preview.preview_conversion", conversion_id=conversion_id))


@preview_bp.route("/preview/<int:conversion_id>/export/<fmt>")
def export_conversion(conversion_id: int, fmt: str):
    session = db.session
    conversion = session.get(ConversionHistory, conversion_id)
    if not conversion:
        flash("Data konversi tidak ditemukan.", "danger")
        return redirect(url_for("history.history_list"))

    split_param = request.args.get("split_desc", "auto").strip().lower()
    dbcr_fmt = request.args.get("dbcr_fmt", "raw").strip().lower()
    if dbcr_fmt not in ("standard", "raw"):
        dbcr_fmt = "raw"
    delim = request.args.get("delim", "|") or "|"
    if split_param == "0":
        split_flag = False
    elif split_param == "1":
        split_flag = True
    else:
        split_flag = None

    export_dir = current_app.config["EXPORT_FOLDER"]
    if fmt == "xlsx":
        filepath = export_to_excel(conversion, export_dir, split_desc=split_flag, delimiter=delim, dbcr_fmt=dbcr_fmt)
        conversion.export_filename = os.path.basename(filepath)
        conversion.export_filepath = filepath
        session.commit()
    elif fmt == "csv":
        filepath = export_to_csv(conversion, export_dir, split_desc=split_flag, delimiter=delim, dbcr_fmt=dbcr_fmt)
    elif fmt == "report":
        filepath = export_validation_report(conversion, export_dir)
    else:
        flash("Format export tidak didukung.", "danger")
        return redirect(url_for("preview.preview_conversion", conversion_id=conversion_id))

    return send_file(filepath, as_attachment=True, download_name=os.path.basename(filepath))
