import openpyxl

from modules.file_reader import read_statement_file
from modules.header_detector import detect_headers_in_sheet


def _make_xlsx(tmp_path, name, rows):
    path = tmp_path / name
    wb = openpyxl.Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    wb.save(path)
    return read_statement_file(str(path))[0]


def test_header_row_1(tmp_path):
    sheet = _make_xlsx(tmp_path, "r1.xlsx", [
        ["Posting Date", "Effective Date", "Description", "Amount", "DB/CR", "Balance"],
        ["01/12/2026", "01/12/2026", "Transfer Out", 500000, "DB", 9500000],
    ])
    headers = detect_headers_in_sheet(sheet)
    assert len(headers) == 1
    assert headers[0].row_number == 1
    assert headers[0].status == "Valid"


def test_header_row_3_or_more(tmp_path):
    sheet = _make_xlsx(tmp_path, "r4.xlsx", [
        ["PT BANK CORPORA TBK"],
        ["Account Number: 123-456-789"],
        [],
        ["Posting Date", "Transaction Details", "Nominal", "DB/CR", "Saldo"],
        ["01/12/2026", "Incoming Wire", 2000000, "CR", 11500000],
    ])
    headers = detect_headers_in_sheet(sheet)
    assert len(headers) == 1
    assert headers[0].row_number == 4
    assert headers[0].status == "Valid"


def test_header_starting_at_col_c_and_col_f(tmp_path):
    # Starts at col C (index 3)
    sheet_c = _make_xlsx(tmp_path, "colc.xlsx", [
        [None, None, "Info Rekening: 999"],
        [None, None, "Posting Date", "Effective Date", "Description", "Amount", "DB/CR", "Balance"],
        [None, None, "01/12/2026", "01/12/2026", "Payment", 100000, "DB", 900000],
    ])
    hdrs_c = detect_headers_in_sheet(sheet_c)
    assert len(hdrs_c) == 1
    assert hdrs_c[0].row_number == 2
    assert hdrs_c[0].column_mapping[3]["col_letter"] == "C"
    assert hdrs_c[0].column_mapping[3]["target_name"] == "Posting Date"

    # Starts at col F (index 6)
    sheet_f = _make_xlsx(tmp_path, "colf.xlsx", [
        [None] * 5 + ["Posting Date", "Description", "Amount", "Balance"],
        [None] * 5 + ["02/12/2026", "Biaya Admin", -25000, 875000],
    ])
    hdrs_f = detect_headers_in_sheet(sheet_f)
    assert len(hdrs_f) == 1
    assert hdrs_f[0].column_mapping[6]["col_letter"] == "F"


def test_header_case_and_whitespace_normalization(tmp_path):
    sheet = _make_xlsx(tmp_path, "spaces.xlsx", [
        ["  posting   date ", "TRANSACTION\tDESCRIPTION", "  aMoUnT  ", " db/cr "],
        ["01/12/2026", "Pembayaran Supplier", 750000, "DB"],
    ])
    headers = detect_headers_in_sheet(sheet)
    assert len(headers) == 1
    assert headers[0].matched_headers_count == 4
    assert headers[0].status == "Valid"


def test_header_lookalike_and_description_with_account_word(tmp_path):
    sheet = _make_xlsx(tmp_path, "lookalike.xlsx", [
        ["Account Statement Report", "Period 01/12/2026"],
        ["Posting Date", "Description", "Amount", "DB/CR", "Balance"],
        ["01/12/2026", "Account Statement Monthly Fee", 50000, "DB", 950000],
        ["02/12/2026", "Posting Date Adjustment Note", 100000, "CR", 1050000],
        ["Summary Total", "Posting Date"],
    ])
    headers = detect_headers_in_sheet(sheet)
    # Only row 2 is a genuine table header; rows 1, 3, 4, 5 must NOT be detected as headers
    assert len(headers) == 1
    assert headers[0].row_number == 2


def test_no_header_found(tmp_path):
    sheet = _make_xlsx(tmp_path, "nohdr.xlsx", [
        ["Laporan Kosong Tanpa Header"],
        ["Catatan Internal", "Tidak ada tabel"],
    ])
    headers = detect_headers_in_sheet(sheet)
    assert headers == []


def test_incomplete_required_header_marks_review(tmp_path):
    sheet = _make_xlsx(tmp_path, "incomplete.xlsx", [
        ["Posting Date", "Branch", "Journal"],
        ["01/12/2026", "001", "TRF"],
    ])
    headers = detect_headers_in_sheet(sheet)
    assert len(headers) == 1
    assert headers[0].status == "Review"
    assert "Transaction Description" in headers[0].missing_required
