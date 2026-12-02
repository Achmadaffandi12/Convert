import csv
import os
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

import openpyxl
from openpyxl.utils import get_column_letter
import xlrd


@dataclass
class CellData:
    row: int          # 1-based Excel/CSV row
    col: int          # 1-based column index
    col_letter: str   # e.g. 'A', 'B', ...
    value: Any        # Raw value (datetime, int, float, str, None)
    number_format: str = ""
    col_start: int = 0
    col_end: int = 0

    def __post_init__(self):
        if self.col_start <= 0:
            self.col_start = self.col
        if self.col_end <= 0:
            self.col_end = self.col

    @property
    def is_empty(self) -> bool:
        if self.value is None:
            return True
        if isinstance(self.value, str) and not self.value.strip():
            return True
        return False

    @property
    def display_value(self) -> str:
        if self.value is None:
            return ""
        if isinstance(self.value, datetime):
            return self.value.strftime("%d/%m/%Y")
        if isinstance(self.value, date):
            return self.value.strftime("%d/%m/%Y")
        return str(self.value).strip()


@dataclass
class RowData:
    row_number: int
    cells: dict[int, CellData] = field(default_factory=dict)

    def non_empty_cells(self) -> list[CellData]:
        return [c for _, c in sorted(self.cells.items()) if not c.is_empty]

    def resolve_col(self, col_idx: int, col_start: int | None = None, col_end: int | None = None) -> CellData | None:
        """
        Retrieve cell for a mapped header column, accounting for horizontal merged cells
        in Excel exports (e.g. Crystal Reports / BNI) where header and data merge spans
        are slightly shifted or overlap.
        """
        h_start = col_start or col_idx
        h_end = col_end or col_idx

        direct = self.cells.get(col_idx)
        if direct is not None and not direct.is_empty and h_start == h_end and direct.col_start == direct.col_end:
            return direct

        best_cell = None
        best_score = None
        h_mid = (h_start + h_end) / 2.0

        for cell in self.cells.values():
            if cell.is_empty:
                continue
            ov_start = max(h_start, cell.col_start)
            ov_end = min(h_end, cell.col_end)
            overlap = ov_end - ov_start + 1
            if overlap <= 0:
                continue
            c_mid = (cell.col_start + cell.col_end) / 2.0
            score = (overlap, -abs(c_mid - h_mid))
            if best_score is None or score > best_score:
                best_score = score
                best_cell = cell

        return best_cell

    def resolve_segment_cells(self, column_mapping: dict[int, dict]) -> dict[str, CellData]:
        """
        Assign each non-empty cell in this row to at most ONE mapped target column
        by best horizontal span overlap, preventing a single wide merged cell from
        being double-counted across two neighboring columns.
        """
        candidates: list[tuple[tuple[int, float], int, str, CellData]] = []
        for col_idx, info in column_mapping.items():
            h_start = info.get("col_start") or col_idx
            h_end = info.get("col_end") or col_idx
            h_mid = (h_start + h_end) / 2.0
            target_name = info["target_name"]

            for cell in self.cells.values():
                if cell.is_empty:
                    continue
                ov_start = max(h_start, cell.col_start)
                ov_end = min(h_end, cell.col_end)
                overlap = ov_end - ov_start + 1
                if overlap <= 0:
                    continue
                c_mid = (cell.col_start + cell.col_end) / 2.0
                score = (overlap, -abs(c_mid - h_mid))
                candidates.append((score, col_idx, target_name, cell))

        # Highest overlap score wins; each physical cell (row, col) and each target gets one assignment
        candidates.sort(key=lambda item: item[0], reverse=True)
        assigned_cells: set[tuple[int, int]] = set()
        result: dict[str, CellData] = {}
        for _, _, target_name, cell in candidates:
            cell_key = (cell.row, cell.col)
            if cell_key in assigned_cells or target_name in result:
                continue
            assigned_cells.add(cell_key)
            result[target_name] = cell
        return result

    @property
    def is_blank(self) -> bool:
        return len(self.non_empty_cells()) == 0

    def to_display_dict(self) -> dict[str, str]:
        return {c.col_letter: c.display_value for c in self.non_empty_cells()}


@dataclass
class SheetData:
    name: str
    max_row: int
    max_col: int
    rows: list[RowData] = field(default_factory=list)

    def get_preview_rows(self, limit: int = 12) -> list[dict]:
        preview = []
        for r in self.rows:
            if not r.is_blank:
                preview.append(
                    {
                        "row_number": r.row_number,
                        "cells": {c.col_letter: c.display_value for _, c in sorted(r.cells.items())},
                    }
                )
                if len(preview) >= limit:
                    break
        return preview


class FileReadError(Exception):
    """Raised when a source file cannot be read or is invalid."""


def _detect_csv_encoding(filepath: str) -> str:
    encodings = ["utf-8-sig", "utf-8", "cp1252", "latin-1"]
    with open(filepath, "rb") as fh:
        raw = fh.read(65536)
    for enc in encodings:
        try:
            raw.decode(enc)
            return enc
        except UnicodeDecodeError:
            continue
    return "latin-1"


def _detect_csv_delimiter(sample_text: str) -> str:
    candidates = [",", ";", "\t", "|"]
    try:
        dialect = csv.Sniffer().sniff(sample_text, delimiters="".join(candidates))
        if dialect.delimiter in candidates:
            return dialect.delimiter
    except csv.Error:
        pass
    counts = {d: sample_text.count(d) for d in candidates}
    best = max(counts, key=counts.get)
    return best if counts[best] > 0 else ","


def _read_xlsx(filepath: str) -> list[SheetData]:
    try:
        wb = openpyxl.load_workbook(filepath, data_only=True, read_only=False)
    except Exception as exc:
        raise FileReadError(f"Gagal membaca file Excel (.xlsx): {exc}") from exc

    sheets: list[SheetData] = []
    try:
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            max_r = ws.max_row or 0
            max_c = ws.max_column or 0
            merge_spans: dict[tuple[int, int], tuple[int, int]] = {}
            for rng in ws.merged_cells.ranges:
                merge_spans[(rng.min_row, rng.min_col)] = (rng.min_col, rng.max_col)

            rows: list[RowData] = []
            for r_idx in range(1, max_r + 1):
                row_cells: dict[int, CellData] = {}
                for c_idx in range(1, max_c + 1):
                    cell = ws.cell(row=r_idx, column=c_idx)
                    val = cell.value
                    fmt = str(cell.number_format or "")
                    if val is not None and not (isinstance(val, str) and val == ""):
                        c_start, c_end = merge_spans.get((r_idx, c_idx), (c_idx, c_idx))
                        row_cells[c_idx] = CellData(
                            row=r_idx,
                            col=c_idx,
                            col_letter=get_column_letter(c_idx),
                            value=val,
                            number_format=fmt,
                            col_start=c_start,
                            col_end=c_end,
                        )
                rows.append(RowData(row_number=r_idx, cells=row_cells))
            sheets.append(
                SheetData(
                    name=sheet_name,
                    max_row=max_r,
                    max_col=max_c,
                    rows=rows,
                )
            )
    finally:
        wb.close()
    return sheets


def _read_xls(filepath: str) -> list[SheetData]:
    try:
        try:
            wb = xlrd.open_workbook(filepath, formatting_info=True)
        except NotImplementedError:
            wb = xlrd.open_workbook(filepath, formatting_info=False)
    except Exception as exc:
        raise FileReadError(f"Gagal membaca file Excel 97-2003 (.xls): {exc}") from exc

    sheets: list[SheetData] = []
    for sheet_idx in range(wb.nsheets):
        ws = wb.sheet_by_index(sheet_idx)
        max_r = ws.nrows
        max_c = ws.ncols
        merge_spans: dict[tuple[int, int], tuple[int, int]] = {}
        for rlo, rhi, clo, chi in getattr(ws, "merged_cells", []):
            # xlrd merged_cells are 0-based [rlo, rhi) and [clo, chi)
            merge_spans[(rlo + 1, clo + 1)] = (clo + 1, chi)

        rows: list[RowData] = []
        for r_idx in range(max_r):
            row_cells: dict[int, CellData] = {}
            for c_idx in range(max_c):
                cell = ws.cell(r_idx, c_idx)
                val = cell.value
                if cell.ctype == xlrd.XL_CELL_EMPTY:
                    continue
                if cell.ctype == xlrd.XL_CELL_DATE:
                    try:
                        val = xlrd.xldate_as_datetime(val, wb.datemode)
                    except Exception:
                        val = str(val)
                elif cell.ctype == xlrd.XL_CELL_BOOLEAN:
                    val = bool(val)
                elif isinstance(val, str) and val == "":
                    continue
                one_r = r_idx + 1
                one_c = c_idx + 1
                c_start, c_end = merge_spans.get((one_r, one_c), (one_c, one_c))
                row_cells[one_c] = CellData(
                    row=one_r,
                    col=one_c,
                    col_letter=get_column_letter(one_c),
                    value=val,
                    number_format="",
                    col_start=c_start,
                    col_end=c_end,
                )
            rows.append(RowData(row_number=r_idx + 1, cells=row_cells))
        sheets.append(
            SheetData(
                name=ws.name,
                max_row=max_r,
                max_col=max_c,
                rows=rows,
            )
        )
    return sheets


def _read_csv(filepath: str) -> list[SheetData]:
    encoding = _detect_csv_encoding(filepath)
    try:
        with open(filepath, "r", encoding=encoding, newline="") as fh:
            sample = fh.read(8192)
            fh.seek(0)
            delimiter = _detect_csv_delimiter(sample)
            reader = csv.reader(fh, delimiter=delimiter)
            rows: list[RowData] = []
            max_c = 0
            for r_idx, raw_row in enumerate(reader, start=1):
                if len(raw_row) > max_c:
                    max_c = len(raw_row)
                row_cells: dict[int, CellData] = {}
                for c_idx, val in enumerate(raw_row, start=1):
                    if val is not None and val != "":
                        row_cells[c_idx] = CellData(
                            row=r_idx,
                            col=c_idx,
                            col_letter=get_column_letter(c_idx),
                            value=val,
                            number_format="",
                        )
                rows.append(RowData(row_number=r_idx, cells=row_cells))
    except Exception as exc:
        raise FileReadError(f"Gagal membaca file CSV: {exc}") from exc

    return [
        SheetData(
            name="CSV",
            max_row=len(rows),
            max_col=max_c,
            rows=rows,
        )
    ]


def read_statement_file(filepath: str) -> list[SheetData]:
    """Read .xlsx, .xls, or .csv file into a list of SheetData objects."""
    if not os.path.exists(filepath):
        raise FileReadError("File sumber tidak ditemukan di server.")
    ext = os.path.splitext(filepath)[1].lower()
    if ext == ".xlsx":
        return _read_xlsx(filepath)
    if ext == ".xls":
        return _read_xls(filepath)
    if ext == ".csv":
        return _read_csv(filepath)
    raise FileReadError(f"Format file '{ext}' tidak didukung. Gunakan .xlsx, .xls, atau .csv.")


def get_workbook_summary(filepath: str) -> list[dict]:
    """Return worksheet metadata and structure preview for worksheet selection."""
    sheets = read_statement_file(filepath)
    summaries = []
    for s in sheets:
        non_empty_rows = sum(1 for r in s.rows if not r.is_blank)
        summaries.append(
            {
                "name": s.name,
                "max_row": s.max_row,
                "max_col": s.max_col,
                "non_empty_rows": non_empty_rows,
                "preview_rows": s.get_preview_rows(limit=10),
            }
        )
    return summaries
