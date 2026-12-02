import csv
import json
import os
import re
from datetime import datetime, timezone

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from config import MASTER_TEMPLATE_HEADERS
from database.db import ConversionHistory
from modules.data_cleaner import build_description_split_columns, resolve_display_db_cr


def _safe_bank_slug(bank_name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]+", "_", (bank_name or "Bank").strip()).strip("_")
    return cleaned or "Bank"


def build_export_filename(bank_name: str, ext: str = "xlsx") -> str:
    date_tag = datetime.now(timezone.utc).strftime("%Y%m%d")
    slug = _safe_bank_slug(bank_name)
    return f"BankStatement_Converted_{slug}_{date_tag}.{ext}"


def _build_export_headers_and_rows(
    included_rows: list,
    split_desc: bool | None = None,
    delimiter: str = "|",
    as_strings: bool = False,
    dbcr_fmt: str = "raw",
) -> tuple[list[str], list[list], int]:
    """
    Build export headers and row matrices.
    When split_desc is enabled (or auto-detected with delimiter present),
    inserts split description columns + MID immediately after Transaction Description.
    """
    if split_desc is False:
        split_headers, split_map = [], {}
    else:
        split_headers, split_map = build_description_split_columns(included_rows, delimiter=delimiter)

    split_count = len(split_headers)
    if split_count > 0:
        headers = MASTER_TEMPLATE_HEADERS[:6] + split_headers + MASTER_TEMPLATE_HEADERS[6:]
    else:
        headers = list(MASTER_TEMPLATE_HEADERS)

    matrix = []
    for row_obj in included_rows:
        if as_strings:
            amt_val = f"{row_obj.amount:.2f}" if row_obj.amount is not None else ""
            bal_val = f"{row_obj.balance:.2f}" if row_obj.balance is not None else ""
        else:
            amt_val = float(row_obj.amount) if row_obj.amount is not None else None
            bal_val = float(row_obj.balance) if row_obj.balance is not None else None

        prefix = [
            row_obj.posting_date or "",
            row_obj.effective_date or "",
            row_obj.branch or "",
            "",  # Column 4 MUST remain empty
            row_obj.journal or "",
            row_obj.transaction_description or "",
        ]
        if split_count > 0:
            prefix.extend(split_map.get(row_obj.id, [""] * split_count))

        suffix = [
            amt_val,
            resolve_display_db_cr(row_obj, dbcr_fmt=dbcr_fmt),
            bal_val,
        ]
        matrix.append(prefix + suffix)

    return headers, matrix, split_count


def export_to_excel(
    conversion: ConversionHistory,
    export_folder: str,
    split_desc: bool | None = None,
    delimiter: str = "|",
    dbcr_fmt: str = "raw",
) -> str:
    """
    Generate the Master Template Excel (.xlsx) file.
    Column 4 MUST remain present and empty. Audit metadata is NOT included here.
    """
    os.makedirs(export_folder, exist_ok=True)
    filename = build_export_filename(conversion.bank_name, "xlsx")
    filepath = os.path.join(export_folder, filename)

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Master Statement"

    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="163A5F", end_color="163A5F", fill_type="solid")
    header_align = Alignment(horizontal="center", vertical="center")

    included_rows = [r for r in conversion.rows if r.is_included]
    headers, matrix, split_count = _build_export_headers_and_rows(
        included_rows,
        split_desc=split_desc,
        delimiter=delimiter,
        as_strings=False,
        dbcr_fmt=dbcr_fmt,
    )
    total_cols = len(headers)
    amount_col_idx = 7 + split_count
    db_cr_col_idx = 8 + split_count
    balance_col_idx = 9 + split_count

    for col_idx, header_text in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=col_idx, value=header_text)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = header_align

    ws.row_dimensions[1].height = 24

    for r_offset, values in enumerate(matrix, start=2):
        for col_idx, val in enumerate(values, start=1):
            c = ws.cell(row=r_offset, column=col_idx, value=val)
            if col_idx in (1, 2):
                c.number_format = "@"
                c.alignment = Alignment(horizontal="center")
            elif col_idx in (amount_col_idx, balance_col_idx) and val is not None:
                c.number_format = "#,##0.00"
                c.alignment = Alignment(horizontal="right")
            elif col_idx == db_cr_col_idx:
                c.alignment = Alignment(horizontal="center")

    last_row = max(1, len(matrix) + 1)

    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(total_cols)}{last_row}"

    min_widths = {
        1: 14,
        2: 14,
        3: 12,
        4: 4,
        5: 14,
        6: 42,
        amount_col_idx: 16,
        db_cr_col_idx: 10,
        balance_col_idx: 18,
    }
    for col_idx in range(1, total_cols + 1):
        if col_idx == 4:
            ws.column_dimensions[get_column_letter(col_idx)].width = 4
            continue
        max_len = len(headers[col_idx - 1])
        for r_i in range(2, last_row + 1):
            v = ws.cell(row=r_i, column=col_idx).value
            if v is not None:
                max_len = max(max_len, len(str(v)))
        base_min = min_widths.get(col_idx, 18)
        ws.column_dimensions[get_column_letter(col_idx)].width = min(max(max_len + 4, base_min), 65)

    wb.save(filepath)
    wb.close()
    return filepath


def export_to_csv(
    conversion: ConversionHistory,
    export_folder: str,
    split_desc: bool | None = None,
    delimiter: str = "|",
    dbcr_fmt: str = "raw",
) -> str:
    """Export Master Template (with optional split description columns) to UTF-8 CSV."""
    os.makedirs(export_folder, exist_ok=True)
    filename = build_export_filename(conversion.bank_name, "csv")
    filepath = os.path.join(export_folder, filename)

    included_rows = [r for r in conversion.rows if r.is_included]
    headers, matrix, _ = _build_export_headers_and_rows(
        included_rows,
        split_desc=split_desc,
        delimiter=delimiter,
        as_strings=True,
        dbcr_fmt=dbcr_fmt,
    )
    with open(filepath, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(headers)
        writer.writerows(matrix)
    return filepath


def export_validation_report(conversion: ConversionHistory, export_folder: str) -> str:
    """
    Export separate Validation & Audit Report workbook containing:
    1. Detection Summary per worksheet
    2. Header Detection Details
    3. Full Transaction & Non-Transaction Audit Trail
    """
    os.makedirs(export_folder, exist_ok=True)
    date_tag = datetime.now(timezone.utc).strftime("%Y%m%d")
    slug = _safe_bank_slug(conversion.bank_name)
    filename = f"Validation_Report_{slug}_{date_tag}_{conversion.id}.xlsx"
    filepath = os.path.join(export_folder, filename)

    wb = openpyxl.Workbook()
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="163A5F", end_color="163A5F", fill_type="solid")

    # Sheet 1: Detection Summary
    ws_sum = wb.active
    ws_sum.title = "Detection Summary"
    sum_headers = [
        "Source File",
        "Worksheet",
        "Scanned Rows",
        "Headers Found",
        "Transaction Segments",
        "Transactions Read",
        "Blank Rows",
        "Non-Transaction Rows",
        "Review Rows",
        "Unrecognized Rows",
        "Unmapped Source Columns",
        "Notes",
    ]
    for c_idx, h in enumerate(sum_headers, start=1):
        c = ws_sum.cell(row=1, column=c_idx, value=h)
        c.font = header_font
        c.fill = header_fill
    for r_idx, det in enumerate(conversion.details, start=2):
        unmapped = ", ".join(u.get("source_header", "") for u in det.get_unmapped_columns())
        vals = [
            conversion.source_filename,
            det.worksheet_name,
            det.scanned_rows,
            det.headers_found,
            det.transaction_segments,
            det.transactions_read,
            det.blank_rows,
            det.non_transaction_rows,
            det.review_rows,
            det.unrecognized_rows,
            unmapped,
            det.detection_notes or "",
        ]
        for c_idx, v in enumerate(vals, start=1):
            ws_sum.cell(row=r_idx, column=c_idx, value=v)
    ws_sum.freeze_panes = "A2"

    # Sheet 2: Header Detection Details
    ws_hdr = wb.create_sheet("Header Details")
    hdr_headers = ["Worksheet", "Header No.", "Excel Row", "Matched Headers", "Confidence (%)", "Status", "Missing Required", "Column Mapping"]
    for c_idx, h in enumerate(hdr_headers, start=1):
        c = ws_hdr.cell(row=1, column=c_idx, value=h)
        c.font = header_font
        c.fill = header_fill
    h_row = 2
    for det in conversion.details:
        for hd in det.get_header_details():
            mapping_str = "; ".join(f"{col}: {m['source']} -> {m['target']}" for col, m in hd.get("mapping", {}).items())
            vals = [
                det.worksheet_name,
                hd.get("header_no"),
                hd.get("excel_row"),
                hd.get("matched_headers"),
                hd.get("confidence"),
                hd.get("status"),
                ", ".join(hd.get("missing_required", [])),
                mapping_str,
            ]
            for c_idx, v in enumerate(vals, start=1):
                ws_hdr.cell(row=h_row, column=c_idx, value=v)
            h_row += 1
    ws_hdr.freeze_panes = "A2"

    # Sheet 3: Transaction Audit Trail
    ws_aud = wb.create_sheet("Transaction Audit")
    aud_headers = [
        "Source File",
        "Source Sheet",
        "Source Row",
        "Detected Header Row",
        "Segment",
        "Processing Status",
        "Reason / Validation",
        "Column Mapping",
        "Raw Values",
    ]
    for c_idx, h in enumerate(aud_headers, start=1):
        c = ws_aud.cell(row=1, column=c_idx, value=h)
        c.font = header_font
        c.fill = header_fill
    for r_idx, aud in enumerate(conversion.audits, start=2):
        vals = [
            aud.source_file,
            aud.source_sheet,
            aud.source_row,
            aud.detected_header_row or "",
            aud.source_segment,
            aud.processing_status,
            aud.status_reason or "",
            aud.source_column_mapping,
            aud.raw_values_json,
        ]
        for c_idx, v in enumerate(vals, start=1):
            ws_aud.cell(row=r_idx, column=c_idx, value=v)
    ws_aud.freeze_panes = "A2"

    for ws in (ws_sum, ws_hdr, ws_aud):
        for col in ws.columns:
            max_len = max((len(str(cell.value or "")) for cell in col), default=10)
            ws.column_dimensions[get_column_letter(col[0].column)].width = min(max(max_len + 3, 12), 55)

    wb.save(filepath)
    wb.close()
    return filepath
