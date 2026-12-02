from .file_reader import SheetData
from .header_detector import DetectedHeader
from .header_normalizer import normalize_header


def build_segment_mappings(
    sheet: SheetData,
    detected_headers: list[DetectedHeader],
    manual_source_overrides: dict[str, str] | None = None,
) -> list[dict]:
    """
    Create independent table segments from detected headers.
    Each segment spans from header.row_number + 1 up to the row before the next header (or end of sheet).
    """
    if not detected_headers:
        return []

    overrides = {
        normalize_header(k, case_sensitive=False): v
        for k, v in (manual_source_overrides or {}).items()
        if k and v
    }

    segments = []
    total_rows = sheet.max_row

    for idx, hdr in enumerate(detected_headers):
        start_row = hdr.row_number + 1
        if idx + 1 < len(detected_headers):
            end_row = detected_headers[idx + 1].row_number - 1
        else:
            end_row = total_rows

        # Apply any manual overrides on top of detected header mapping & unmapped columns
        col_map = dict(hdr.column_mapping)
        unmapped = []
        for u in hdr.unmapped_columns:
            norm_u = normalize_header(u["source_header"], case_sensitive=False)
            if norm_u in overrides and overrides[norm_u] != "__IGNORE__":
                col_map[u["col_idx"]] = {
                    "col_idx": u["col_idx"],
                    "col_letter": u["col_letter"],
                    "col_start": u.get("col_start", u["col_idx"]),
                    "col_end": u.get("col_end", u["col_idx"]),
                    "source_header": u["source_header"],
                    "target_name": overrides[norm_u],
                    "required": False,
                    "match_type": "manual_override",
                }
            else:
                unmapped.append(u)

        # Build reverse lookup target -> list[col_idx] (ordered by col_idx)
        target_to_cols: dict[str, list[int]] = {}
        for col_idx, info in sorted(col_map.items()):
            target_to_cols.setdefault(info["target_name"], []).append(col_idx)

        segments.append(
            {
                "segment_no": idx + 1,
                "header": hdr,
                "header_row": hdr.row_number,
                "start_row": start_row,
                "end_row": end_row,
                "column_mapping": col_map,
                "target_to_cols": target_to_cols,
                "unmapped_columns": unmapped,
            }
        )

    return segments


def extract_unique_source_columns(sheet: SheetData, detected_headers: list[DetectedHeader]) -> list[dict]:
    """
    Collect all unique source header columns found across detected headers in a sheet,
    paired with sample data from the first few rows below each header for Manual Mapping UI.
    """
    rows_by_num = {r.row_number: r for r in sheet.rows}
    seen: dict[str, dict] = {}

    for hdr in detected_headers:
        # Collect up to 3 sample rows below this header
        sample_rows = []
        r_num = hdr.row_number + 1
        while r_num <= sheet.max_row and len(sample_rows) < 3:
            row_obj = rows_by_num.get(r_num)
            if row_obj and not row_obj.is_blank:
                sample_rows.append(row_obj)
            r_num += 1

        all_cols = list(hdr.column_mapping.values()) + [
            {
                "col_idx": u["col_idx"],
                "col_letter": u["col_letter"],
                "source_header": u["source_header"],
                "target_name": "",
                "required": False,
            }
            for u in hdr.unmapped_columns
        ]

        for col_info in sorted(all_cols, key=lambda x: x["col_idx"]):
            src = col_info["source_header"]
            key = normalize_header(src, case_sensitive=False)
            if not key:
                continue
            samples = []
            for sr in sample_rows:
                cell = sr.resolve_col(col_info["col_idx"], col_info.get("col_start"), col_info.get("col_end"))
                if cell and not cell.is_empty:
                    samples.append(cell.display_value)
            if key not in seen:
                seen[key] = {
                    "source_header": src,
                    "col_letter": col_info["col_letter"],
                    "target_name": col_info.get("target_name", ""),
                    "required": bool(col_info.get("required", False)),
                    "samples": samples,
                }
            elif not seen[key]["samples"] and samples:
                seen[key]["samples"] = samples

    return list(seen.values())
