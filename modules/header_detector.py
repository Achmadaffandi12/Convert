import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from .file_reader import RowData, SheetData
from .header_normalizer import build_alias_lookup, normalize_header, normalize_loose


_DATE_LIKE_RE = re.compile(
    r"^(\d{1,4}[-/\.]\d{1,2}[-/\.]\d{1,4})(\s+\d{1,2}:\d{2}(:\d{2})?)?$"
)
_NUMERIC_LIKE_RE = re.compile(
    r"^\(?[-+]?\s*(rp\.?|idr|usd|\$|eur)?\s*\d[\d.,]*\)?$",
    re.IGNORECASE,
)


def _looks_like_date_value(val: Any) -> bool:
    if isinstance(val, (datetime, date)):
        return True
    if isinstance(val, str):
        s = val.strip()
        if _DATE_LIKE_RE.match(s):
            return True
    return False


def _looks_like_numeric_value(val: Any) -> bool:
    if isinstance(val, bool):
        return False
    if isinstance(val, (int, float)):
        return True
    if isinstance(val, str):
        s = val.strip()
        if not s:
            return False
        if _NUMERIC_LIKE_RE.match(s) and any(ch.isdigit() for ch in s):
            return True
    return False


@dataclass
class DetectedHeader:
    header_no: int
    row_number: int
    matched_headers_count: int
    total_non_empty_cells: int
    confidence: float
    status: str  # Valid, Review
    column_mapping: dict[int, dict] = field(default_factory=dict)
    unmapped_columns: list[dict] = field(default_factory=list)
    missing_required: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_summary_dict(self) -> dict:
        return {
            "header_no": self.header_no,
            "excel_row": self.row_number,
            "matched_headers": self.matched_headers_count,
            "total_cells": self.total_non_empty_cells,
            "confidence": round(self.confidence * 100, 1),
            "status": self.status,
            "missing_required": self.missing_required,
            "notes": self.notes,
            "mapping": {
                v["col_letter"]: {
                    "source": v["source_header"],
                    "target": v["target_name"],
                }
                for _, v in sorted(self.column_mapping.items())
            },
        }


def detect_headers_in_sheet(
    sheet: SheetData,
    header_configs: list[dict] | None = None,
    case_sensitive: bool = False,
    trim_whitespace: bool = True,
    allow_repeated_headers: bool = True,
    manual_source_overrides: dict[str, str] | None = None,
    forced_header_rows: set[int] | None = None,
    ignored_header_rows: set[int] | None = None,
) -> list[DetectedHeader]:
    """
    Scan ALL rows and ALL columns of a worksheet to automatically locate
    all occurrences of transaction table headers without requiring row numbers.
    """
    forced_rows = forced_header_rows or set()
    ignored_rows = ignored_header_rows or set()
    overrides = {
        normalize_header(k, case_sensitive=False): v
        for k, v in (manual_source_overrides or {}).items()
        if k and v
    }

    exact_lookup, loose_lookup, active_configs = build_alias_lookup(
        header_configs, case_sensitive=case_sensitive
    )

    required_targets = {
        cfg["target_name"] for cfg in active_configs if cfg.get("required")
    }
    has_split_amount_config = any(
        cfg["target_name"] in ("Debit Amount", "Credit Amount")
        for cfg in active_configs
    )

    detected: list[DetectedHeader] = []
    rows_by_idx = sheet.rows

    for idx, row_obj in enumerate(rows_by_idx):
        if row_obj.row_number in ignored_rows:
            continue
        if row_obj.is_blank:
            continue

        non_empty = row_obj.non_empty_cells()
        is_forced = row_obj.row_number in forced_rows

        # Count cells that look like dates or numbers (collision check)
        date_cell_count = 0
        numeric_cell_count = 0
        for cell in non_empty:
            if _looks_like_date_value(cell.value):
                date_cell_count += 1
            elif _looks_like_numeric_value(cell.value):
                numeric_cell_count += 1

        # A row containing both date-like and numeric-like values is almost certainly
        # a transaction row (unless explicitly forced by user review).
        if not is_forced and date_cell_count >= 1 and numeric_cell_count >= 1:
            continue
        # A row where majority of cells are numbers/dates is data, not header
        if not is_forced and (date_cell_count + numeric_cell_count) >= max(2, len(non_empty) * 0.5):
            continue

        matched_cols: dict[int, dict] = {}
        unmapped_cols: list[dict] = []
        used_targets: set[str] = set()
        exact_match_count = 0

        for cell in non_empty:
            # Skip cells whose raw values are dates or numbers from header matching
            if _looks_like_date_value(cell.value) or _looks_like_numeric_value(cell.value):
                unmapped_cols.append(
                    {
                        "col_idx": cell.col,
                        "col_letter": cell.col_letter,
                        "source_header": cell.display_value,
                    }
                )
                continue

            raw_text = cell.display_value
            norm_cs = normalize_header(raw_text, case_sensitive=case_sensitive, trim_whitespace=trim_whitespace)
            norm_ci = normalize_header(raw_text, case_sensitive=False, trim_whitespace=True)
            loose = normalize_loose(raw_text)

            match_info = None
            match_type = "none"

            # 1. Check manual source overrides first
            if norm_ci in overrides:
                target_override = overrides[norm_ci]
                if target_override == "__IGNORE__":
                    unmapped_cols.append(
                        {
                            "col_idx": cell.col,
                            "col_letter": cell.col_letter,
                            "source_header": raw_text,
                        }
                    )
                    continue
                match_info = {
                    "target_name": target_override,
                    "required": target_override in required_targets,
                    "configured_source": raw_text,
                }
                match_type = "manual_override"
            elif norm_cs in exact_lookup:
                match_info = exact_lookup[norm_cs]
                match_type = "exact"
                exact_match_count += 1
            elif loose in loose_lookup and len(raw_text) <= 60:
                match_info = loose_lookup[loose]
                match_type = "loose"

            if match_info:
                target_name = match_info["target_name"]
                if target_name in used_targets:
                    # Duplicate target in same row: skip secondary match unless distinct
                    unmapped_cols.append(
                        {
                            "col_idx": cell.col,
                            "col_letter": cell.col_letter,
                            "source_header": raw_text,
                        }
                    )
                    continue
                used_targets.add(target_name)
                matched_cols[cell.col] = {
                    "col_idx": cell.col,
                    "col_letter": cell.col_letter,
                    "col_start": cell.col_start,
                    "col_end": cell.col_end,
                    "source_header": raw_text,
                    "target_name": target_name,
                    "required": bool(match_info.get("required")),
                    "match_type": match_type,
                }
            else:
                unmapped_cols.append(
                    {
                        "col_idx": cell.col,
                        "col_letter": cell.col_letter,
                        "col_start": cell.col_start,
                        "col_end": cell.col_end,
                        "source_header": raw_text,
                    }
                )

        if not is_forced:
            # Must match at least 2 distinct header columns
            if len(matched_cols) < 2:
                continue

            # If only 2 cells matched, ensure row isn't a long prose/metadata row
            coverage = len(matched_cols) / max(len(non_empty), 1)
            if len(matched_cols) == 2 and coverage < 0.45:
                continue

            # Reject rows where all matched cells are long sentences (>45 chars)
            if all(len(v["source_header"]) > 45 for v in matched_cols.values()):
                continue

        # Check required targets (handling split Debit/Credit columns gracefully)
        effective_required = set(required_targets)
        has_split_cols = ("Debit Amount" in used_targets) or ("Credit Amount" in used_targets)
        if "Amount" in effective_required and has_split_cols and (has_split_amount_config or "Amount" not in used_targets):
            effective_required.discard("Amount")

        missing_req = sorted(t for t in effective_required if t not in used_targets)

        # Lookahead consistency: verify subsequent non-blank rows align with matched column indices
        lookahead_aligned = 0
        lookahead_checked = 0
        for next_row in rows_by_idx[idx + 1 : idx + 6]:
            if next_row.is_blank:
                continue
            lookahead_checked += 1
            aligned_cells = sum(
                1
                for col_i, m_info in matched_cols.items()
                if next_row.resolve_col(col_i, m_info.get("col_start"), m_info.get("col_end")) is not None
            )
            if aligned_cells >= max(1, len(matched_cols) // 2):
                lookahead_aligned += 1

        # Compute confidence score (0.0 .. 1.0)
        req_total = max(len(effective_required), 1)
        req_matched = len(effective_required) - len(missing_req)
        req_score = req_matched / req_total

        opt_targets = {cfg["target_name"] for cfg in active_configs if not cfg.get("required")}
        opt_matched = len(opt_targets & used_targets)
        opt_score = min(opt_matched / max(len(opt_targets), 1), 1.0)

        coverage_score = len(matched_cols) / max(len(non_empty), 1)
        exact_ratio = exact_match_count / max(len(matched_cols), 1)
        lookahead_score = (lookahead_aligned / lookahead_checked) if lookahead_checked > 0 else 0.7

        confidence = (
            0.45 * req_score
            + 0.15 * opt_score
            + 0.20 * coverage_score
            + 0.10 * exact_ratio
            + 0.10 * lookahead_score
        )
        if is_forced:
            confidence = max(confidence, 0.85)

        # Must meet minimum plausibility unless forced
        if not is_forced and confidence < 0.42 and len(matched_cols) < 3:
            continue

        notes = []
        if missing_req:
            notes.append(f"Header wajib belum ditemukan: {', '.join(missing_req)}")
        if coverage_score < 0.5:
            notes.append("Terdapat beberapa kolom tambahan yang belum dipetakan.")
        if has_split_cols:
            notes.append("Terdeteksi format kolom Debit & Credit terpisah.")

        # Determine Valid vs Review
        has_core_amount = ("Amount" in used_targets) or ("Debit Amount" in used_targets) or ("Credit Amount" in used_targets)
        if not missing_req and has_core_amount and confidence >= 0.55:
            status = "Valid"
        elif is_forced and len(matched_cols) >= 1:
            status = "Valid" if not missing_req else "Review"
        else:
            status = "Review"

        detected.append(
            DetectedHeader(
                header_no=len(detected) + 1,
                row_number=row_obj.row_number,
                matched_headers_count=len(matched_cols),
                total_non_empty_cells=len(non_empty),
                confidence=min(confidence, 1.0),
                status=status,
                column_mapping=matched_cols,
                unmapped_columns=unmapped_cols,
                missing_required=missing_req,
                notes=notes,
            )
        )

        if not allow_repeated_headers:
            break

    return detected
