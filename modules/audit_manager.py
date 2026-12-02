import json
from database.db import ConversionDetail, TransactionAudit


def create_conversion_detail(
    session,
    conversion_id: int,
    worksheet_name: str,
    stats: dict,
    header_details: list,
    unmapped_columns: list,
    notes: str = "",
) -> ConversionDetail:
    detail = ConversionDetail(
        conversion_id=conversion_id,
        worksheet_name=worksheet_name,
        scanned_rows=stats.get("scanned_rows", 0),
        headers_found=stats.get("headers_found", 0),
        transaction_segments=stats.get("transaction_segments", 0),
        transactions_read=stats.get("transactions_read", 0),
        blank_rows=stats.get("blank_rows", 0),
        non_transaction_rows=stats.get("non_transaction_rows", 0),
        review_rows=stats.get("review_rows", 0),
        unrecognized_rows=stats.get("unrecognized_rows", 0),
        header_details_json=json.dumps(header_details),
        unmapped_columns_json=json.dumps(unmapped_columns),
        detection_notes=notes,
    )
    session.add(detail)
    return detail


def record_transaction_audit(
    session,
    conversion_id: int,
    conversion_row_id: int | None,
    source_file: str,
    source_sheet: str,
    source_row: int,
    detected_header_row: int | None,
    source_segment: int,
    column_mapping: dict,
    processing_status: str,
    status_reason: str,
    raw_values: dict,
) -> TransactionAudit:
    serializable_mapping = {
        v["col_letter"]: f"{v['source_header']} -> {v['target_name']}"
        for _, v in sorted(column_mapping.items())
    }
    audit = TransactionAudit(
        conversion_id=conversion_id,
        conversion_row_id=conversion_row_id,
        source_file=source_file,
        source_sheet=source_sheet,
        source_row=source_row,
        detected_header_row=detected_header_row,
        source_segment=source_segment,
        source_column_mapping=json.dumps(serializable_mapping),
        processing_status=processing_status,
        status_reason=status_reason,
        raw_values_json=json.dumps(raw_values, default=str),
    )
    session.add(audit)
    return audit
