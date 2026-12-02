import json
import os
import uuid
from datetime import datetime, timezone
from decimal import Decimal

from database.db import BankProfile, ConversionHistory, ConversionRow, db
from .audit_manager import create_conversion_detail, record_transaction_audit
from .column_mapper import build_segment_mappings
from .data_cleaner import (
    clean_text,
    infer_amount_format_from_values,
    infer_date_format_from_values,
    parse_amount,
    parse_and_standardize_date,
    resolve_debit_credit,
)
from .file_reader import SheetData, read_statement_file
from .header_detector import detect_headers_in_sheet
from .validator import classify_segment_row, extract_description_continuation


def _collect_column_raw_values(sheet: SheetData, segments: list[dict], target_names: tuple[str, ...]) -> list:
    rows_by_num = {r.row_number: r for r in sheet.rows}
    values = []
    for seg in segments:
        col_indices = []
        for t in target_names:
            col_indices.extend(seg["target_to_cols"].get(t, []))
        for r_num in range(seg["start_row"], seg["end_row"] + 1):
            row_obj = rows_by_num.get(r_num)
            if not row_obj or row_obj.is_blank:
                continue
            for c_idx in col_indices:
                info = seg["column_mapping"].get(c_idx, {})
                cell = row_obj.resolve_col(c_idx, info.get("col_start"), info.get("col_end"))
                if cell and not cell.is_empty:
                    values.append(cell.value)
    return values


def process_statement_file(
    filepath: str,
    source_filename: str,
    selected_sheets: list[str] | None = None,
    profile_id: int | None = None,
    bank_name_override: str | None = None,
    date_format_override: str | None = None,
    amount_format_override: str | None = None,
    manual_source_overrides: dict[str, str] | None = None,
    forced_header_rows: dict[str, list[int]] | None = None,
    ignored_header_rows: dict[str, list[int]] | None = None,
    ignored_data_rows: dict[str, list[int]] | None = None,
    included_data_rows: dict[str, list[int]] | None = None,
    existing_conversion_id: int | None = None,
    batch_uuid: str | None = None,
) -> ConversionHistory:
    """
    End-to-end backend processor:
    1. Read workbook & filter to explicitly selected sheets
    2. Run Automatic Header Scanner across all rows/cols (supports repeated headers)
    3. Build independent segment mappings (dynamic column positions)
    4. State-based scan of all rows until end of worksheet
    5. Clean/standardize dates, amounts, text, and Debit/Credit
    6. Preserve exact source order & enforce source_file+source_sheet+source_row uniqueness
    7. Persist ConversionHistory, ConversionDetail, ConversionRow, TransactionAudit
    """
    session = db.session
    sheets = read_statement_file(filepath)

    if selected_sheets:
        selected_set = set(selected_sheets)
        target_sheets = [s for s in sheets if s.name in selected_set]
    else:
        target_sheets = sheets

    if not target_sheets:
        raise ValueError("Tidak ada worksheet yang dipilih atau ditemukan untuk diproses.")

    profile: BankProfile | None = session.get(BankProfile, profile_id) if profile_id else None
    header_configs = None
    case_sensitive = False
    trim_whitespace = True
    allow_repeated_headers = True
    debit_credit_rules: dict = {}
    bank_name = bank_name_override or (profile.bank_name if profile else "Unknown")
    profile_name = profile.profile_name if profile else "Automatic / Manual"
    date_format = date_format_override or (profile.date_format if profile else "auto")
    amount_format = amount_format_override or (profile.amount_format if profile else "auto")

    if profile:
        cfg = profile.get_header_config()
        header_configs = cfg.get("headers") or None
        det_opts = cfg.get("header_detection", {})
        case_sensitive = bool(det_opts.get("case_sensitive", False))
        trim_whitespace = bool(det_opts.get("trim_whitespace", True))
        allow_repeated_headers = bool(det_opts.get("allow_repeated_headers", True))
        debit_credit_rules = profile.get_debit_credit_rules()

    # Reuse or create ConversionHistory
    if existing_conversion_id:
        conversion = session.get(ConversionHistory, existing_conversion_id)
        if not conversion:
            raise ValueError("Data konversi tidak ditemukan untuk diproses ulang.")
        # Clear previous child records before re-processing cleanly
        conversion.details.clear()
        conversion.rows.clear()
        conversion.audits.clear()
        session.flush()
    else:
        conversion = ConversionHistory(
            batch_uuid=batch_uuid or str(uuid.uuid4()),
            source_filename=source_filename,
            stored_filepath=filepath,
        )
        session.add(conversion)
        session.flush()

    conversion.bank_name = bank_name
    conversion.profile_id = profile.id if profile else None
    conversion.profile_name = profile_name
    conversion.conversion_date = datetime.now(timezone.utc).replace(tzinfo=None)
    conversion.worksheets_processed = len(target_sheets)
    conversion.selected_worksheets = json.dumps([s.name for s in target_sheets])
    conversion.date_format_used = date_format
    conversion.amount_format_used = amount_format

    # Uniqueness guard: source_file + source_sheet + source_row
    processed_source_keys: set[tuple[str, str, int]] = set()

    row_order_counter = 0
    total_valid = 0
    total_warning = 0
    total_error = 0
    total_debit_count = 0
    total_credit_count = 0
    total_debit_amount = Decimal("0.00")
    total_credit_amount = Decimal("0.00")
    total_headers_found = 0

    for sheet in target_sheets:
        sheet_forced_hdrs = set((forced_header_rows or {}).get(sheet.name, []))
        sheet_ignored_hdrs = set((ignored_header_rows or {}).get(sheet.name, []))
        sheet_ignored_data = set((ignored_data_rows or {}).get(sheet.name, []))
        sheet_included_data = set((included_data_rows or {}).get(sheet.name, []))

        detected_headers = detect_headers_in_sheet(
            sheet=sheet,
            header_configs=header_configs,
            case_sensitive=case_sensitive,
            trim_whitespace=trim_whitespace,
            allow_repeated_headers=allow_repeated_headers,
            manual_source_overrides=manual_source_overrides,
            forced_header_rows=sheet_forced_hdrs,
            ignored_header_rows=sheet_ignored_hdrs,
        )

        segments = build_segment_mappings(
            sheet=sheet,
            detected_headers=detected_headers,
            manual_source_overrides=manual_source_overrides,
        )

        # Infer formats across the sheet if set to 'auto'
        effective_date_fmt = date_format
        date_is_ambiguous_globally = False
        if (date_format or "auto").lower() == "auto" and segments:
            raw_dates = _collect_column_raw_values(sheet, segments, ("Posting Date", "Effective Date"))
            inferred_df, is_ambig = infer_date_format_from_values(raw_dates)
            if not is_ambig and inferred_df != "ambiguous":
                effective_date_fmt = inferred_df
            else:
                date_is_ambiguous_globally = is_ambig

        effective_amt_fmt = amount_format
        if (amount_format or "auto").lower() == "auto" and segments:
            raw_amts = _collect_column_raw_values(sheet, segments, ("Amount", "Debit Amount", "Credit Amount", "Balance"))
            effective_amt_fmt = infer_amount_format_from_values(raw_amts)

        # Check if sheet uses negative numbers in single Amount column
        sheet_has_neg_amounts = False
        if segments:
            for val in _collect_column_raw_values(sheet, segments, ("Amount",)):
                p = parse_amount(val, amount_format=effective_amt_fmt)
                if p.get("is_negative"):
                    sheet_has_neg_amounts = True
                    break

        sheet_stats = {
            "scanned_rows": sheet.max_row,
            "headers_found": len(detected_headers),
            "transaction_segments": len(segments),
            "transactions_read": 0,
            "blank_rows": 0,
            "non_transaction_rows": 0,
            "review_rows": 0,
            "unrecognized_rows": 0,
        }
        total_headers_found += len(detected_headers)

        header_row_map = {h.row_number: h for h in detected_headers}
        rows_by_num = {r.row_number: r for r in sheet.rows}

        # State-based sequential scan across the entire worksheet
        state = "SEEKING_HEADER"
        current_seg_idx = -1
        last_conv_row: ConversionRow | None = None
        last_conv_source_row: int | None = None

        for r_num in range(1, sheet.max_row + 1):
            row_obj = rows_by_num.get(r_num)
            if row_obj is None:
                continue

            src_key = (source_filename, sheet.name, r_num)
            if src_key in processed_source_keys:
                continue
            processed_source_keys.add(src_key)

            # 1. Check if this row is a detected table header (initial or repeated)
            if r_num in header_row_map:
                hdr_obj = header_row_map[r_num]
                # Advance segment pointer to the segment owned by this header
                for idx, seg in enumerate(segments):
                    if seg["header_row"] == r_num:
                        current_seg_idx = idx
                        break
                state = "HEADER_DETECTED"
                record_transaction_audit(
                    session=session,
                    conversion_id=conversion.id,
                    conversion_row_id=None,
                    source_file=source_filename,
                    source_sheet=sheet.name,
                    source_row=r_num,
                    detected_header_row=r_num,
                    source_segment=current_seg_idx + 1,
                    column_mapping=hdr_obj.column_mapping,
                    processing_status="Repeated Header" if hdr_obj.header_no > 1 else "Header Row",
                    status_reason=f"Header #{hdr_obj.header_no} terdeteksi ({hdr_obj.matched_headers_count} kolom cocok).",
                    raw_values=row_obj.to_display_dict(),
                )
                continue

            if row_obj.is_blank:
                sheet_stats["blank_rows"] += 1
                continue

            # 2. Before first header -> Confirmed Non-Transaction
            if current_seg_idx < 0 or current_seg_idx >= len(segments):
                sheet_stats["non_transaction_rows"] += 1
                record_transaction_audit(
                    session=session,
                    conversion_id=conversion.id,
                    conversion_row_id=None,
                    source_file=source_filename,
                    source_sheet=sheet.name,
                    source_row=r_num,
                    detected_header_row=None,
                    source_segment=0,
                    column_mapping={},
                    processing_status="Confirmed Non-Transaction",
                    status_reason="Baris berada sebelum header tabel transaksi pertama.",
                    raw_values=row_obj.to_display_dict(),
                )
                continue

            active_seg = segments[current_seg_idx]

            # Check if this row is a wrapped description continuation from the previous transaction
            # (e.g. Crystal Reports splits long Transaction Description across page breaks right after a repeated header)
            if state in ("HEADER_DETECTED", "READING_TRANSACTIONS") and last_conv_row is not None:
                cont_text = extract_description_continuation(row_obj, active_seg)
                if cont_text:
                    last_conv_row.transaction_description = clean_text(
                        f"{last_conv_row.transaction_description} {cont_text}"
                    )
                    state = "READING_TRANSACTIONS"
                    sheet_stats["non_transaction_rows"] += 1
                    record_transaction_audit(
                        session=session,
                        conversion_id=conversion.id,
                        conversion_row_id=None,
                        source_file=source_filename,
                        source_sheet=sheet.name,
                        source_row=r_num,
                        detected_header_row=active_seg["header_row"],
                        source_segment=active_seg["segment_no"],
                        column_mapping=active_seg["column_mapping"],
                        processing_status="Description Continuation",
                        status_reason=f"Lanjutan deskripsi digabungkan ke transaksi #{last_conv_row.row_order} (baris sumber R{last_conv_source_row}).",
                        raw_values=row_obj.to_display_dict(),
                    )
                    continue

            classification_res = classify_segment_row(
                row=row_obj,
                segment=active_seg,
                date_format=effective_date_fmt,
                amount_format=effective_amt_fmt,
                ignored_source_rows=sheet_ignored_data,
                included_source_rows=sheet_included_data,
                in_non_transaction_section=(state == "NON_TRANSACTION_SECTION"),
            )

            cls_label = classification_res["classification"]
            reason = classification_res["reason"]
            include = classification_res["include_in_output"]
            fields = classification_res["fields"]

            if not include:
                state = "NON_TRANSACTION_SECTION"
                sheet_stats["non_transaction_rows"] += 1
                record_transaction_audit(
                    session=session,
                    conversion_id=conversion.id,
                    conversion_row_id=None,
                    source_file=source_filename,
                    source_sheet=sheet.name,
                    source_row=r_num,
                    detected_header_row=active_seg["header_row"],
                    source_segment=active_seg["segment_no"],
                    column_mapping=active_seg["column_mapping"],
                    processing_status=cls_label,
                    status_reason=reason,
                    raw_values=row_obj.to_display_dict(),
                )
                continue

            # 3. Standardize & validate transaction row
            state = "READING_TRANSACTIONS"
            validation_msgs: list[str] = []
            validation_status = "Valid"

            if cls_label in ("Potential Transaction", "Unrecognized Row"):
                state = "REVIEW_REQUIRED"
                validation_status = "Warning"
                validation_msgs.append(reason)
                if cls_label == "Unrecognized Row":
                    sheet_stats["unrecognized_rows"] += 1
                else:
                    sheet_stats["review_rows"] += 1

            # Dates
            p_date_res = parse_and_standardize_date(fields["posting_date_raw"], date_format=effective_date_fmt)
            if not p_date_res["valid"]:
                validation_status = "Warning" if p_date_res["ambiguous"] else "Warning"
                if p_date_res["error"]:
                    validation_msgs.append(p_date_res["error"])
            elif date_is_ambiguous_globally and p_date_res["formatted"]:
                # Even if single date looked equal (e.g. 05/05/2026), note dataset ambiguity if needed
                pass

            e_date_res = parse_and_standardize_date(fields["effective_date_raw"], date_format=effective_date_fmt)
            if fields["effective_date_raw"] is not None and not e_date_res["valid"] and e_date_res["error"]:
                validation_status = "Warning"
                validation_msgs.append(f"Effective Date: {e_date_res['error']}")

            # Amounts & DB/CR
            amt_res = parse_amount(fields["amount_raw"], amount_format=effective_amt_fmt) if fields["amount_raw"] is not None else None
            deb_res = parse_amount(fields["debit_raw"], amount_format=effective_amt_fmt) if fields["debit_raw"] is not None else None
            crd_res = parse_amount(fields["credit_raw"], amount_format=effective_amt_fmt) if fields["credit_raw"] is not None else None

            dc_res = resolve_debit_credit(
                amount_res=amt_res,
                debit_res=deb_res,
                credit_res=crd_res,
                db_cr_raw=fields["db_cr_raw"],
                journal_raw=fields["journal_raw"],
                rules=debit_credit_rules,
                sheet_has_negative_amounts=sheet_has_neg_amounts,
            )
            if dc_res["warnings"]:
                validation_status = "Warning"
                validation_msgs.extend(dc_res["warnings"])

            bal_val = None
            if fields["balance_raw"] is not None:
                bal_res = parse_amount(fields["balance_raw"], amount_format=effective_amt_fmt)
                if bal_res["valid"]:
                    bal_val = bal_res["value"]
                else:
                    validation_status = "Warning"
                    validation_msgs.append(f"Saldo: {bal_res['error']}")

            desc_clean = clean_text(fields["description_raw"])
            if not desc_clean and "Transaction Description" in active_seg["target_to_cols"]:
                validation_status = "Warning"
                validation_msgs.append("Deskripsi transaksi kosong.")

            if active_seg["header"].status == "Review":
                validation_status = "Warning"
                validation_msgs.append(
                    f"Header pada baris {active_seg['header_row']} berstatus Review (mapping belum lengkap)."
                )

            if validation_status == "Warning":
                if cls_label == "Confirmed Transaction":
                    sheet_stats["review_rows"] += 1
                total_warning += 1
            elif validation_status == "Error":
                total_error += 1
            else:
                total_valid += 1

            final_amount = dc_res["amount"]
            final_db_cr = dc_res["db_cr"]

            if final_db_cr == "DB":
                total_debit_count += 1
                if final_amount is not None:
                    total_debit_amount += final_amount
            elif final_db_cr == "CR":
                total_credit_count += 1
                if final_amount is not None:
                    total_credit_amount += final_amount

            row_order_counter += 1
            sheet_stats["transactions_read"] += 1

            conv_row = ConversionRow(
                conversion_id=conversion.id,
                row_order=row_order_counter,
                posting_date=p_date_res["formatted"],
                effective_date=e_date_res["formatted"],
                branch=clean_text(fields["branch_raw"]),
                empty_col="",
                journal=clean_text(fields["journal_raw"]),
                transaction_description=desc_clean,
                amount=final_amount,
                db_cr=final_db_cr,
                balance=bal_val,
                validation_status=validation_status,
                validation_messages=json.dumps(validation_msgs),
                row_classification=cls_label,
                raw_row_json=json.dumps(row_obj.to_display_dict(), default=str),
                is_included=True,
            )
            session.add(conv_row)
            session.flush()
            if cls_label == "Confirmed Transaction":
                last_conv_row = conv_row
                last_conv_source_row = r_num

            record_transaction_audit(
                session=session,
                conversion_id=conversion.id,
                conversion_row_id=conv_row.id,
                source_file=source_filename,
                source_sheet=sheet.name,
                source_row=r_num,
                detected_header_row=active_seg["header_row"],
                source_segment=active_seg["segment_no"],
                column_mapping=active_seg["column_mapping"],
                processing_status=cls_label,
                status_reason="; ".join(validation_msgs) if validation_msgs else reason,
                raw_values=row_obj.to_display_dict(),
            )

        # Sheet detection notes
        notes_list = []
        if not detected_headers:
            notes_list.append("Tidak ada header tabel transaksi yang terdeteksi otomatis pada worksheet ini.")
        if date_is_ambiguous_globally:
            notes_list.append("Format tanggal ambigu (DD/MM/YYYY vs MM/DD/YYYY). Silakan konfirmasi format tanggal pada panel review.")

        header_details = [h.to_summary_dict() for h in detected_headers]
        unmapped_all = []
        seen_unmapped = set()
        for seg in segments:
            for u in seg["unmapped_columns"]:
                key = (u["col_letter"], u["source_header"])
                if key not in seen_unmapped:
                    seen_unmapped.add(key)
                    unmapped_all.append(u)

        create_conversion_detail(
            session=session,
            conversion_id=conversion.id,
            worksheet_name=sheet.name,
            stats=sheet_stats,
            header_details=header_details,
            unmapped_columns=unmapped_all,
            notes=" ".join(notes_list),
        )

    conversion.total_transactions = row_order_counter
    conversion.valid_count = total_valid
    conversion.warning_count = total_warning
    conversion.error_count = total_error
    conversion.debit_count = total_debit_count
    conversion.credit_count = total_credit_count
    conversion.total_debit_amount = total_debit_amount
    conversion.total_credit_amount = total_credit_amount
    conversion.headers_found = total_headers_found

    if total_headers_found == 0:
        conversion.status = "Review Required"
    elif total_error > 0 or total_warning > 0:
        conversion.status = "Review Required"
    else:
        conversion.status = "Completed"

    session.commit()
    return conversion
