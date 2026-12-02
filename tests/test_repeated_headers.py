import openpyxl

from modules.transaction_processor import process_statement_file


def test_repeated_headers_two_and_more_times_with_reordered_columns(app, tmp_path):
    path = tmp_path / "repeated_reordered.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Statement"

    # Rows 1-3: Account info
    ws.append(["Bank Corpora Statement"])
    ws.append(["Account No: 00112233"])
    ws.append([])

    # Segment 1 (Row 4): starts at Col C
    ws.append([None, None, "Posting Date", "Effective Date", "Description", "Amount", "DB/CR", "Balance"])
    ws.append([None, None, "01/12/2026", "01/12/2026", "Trx Seg 1 A", 500000, "DB", 9500000])
    ws.append([None, None, "02/12/2026", "02/12/2026", "Trx Seg 1 B", 2000000, "CR", 11500000])

    # Account info & blank rows between tables
    ws.append(["Page 1 of 4"])
    ws.append([])

    # Segment 2 (Row 9): completely different column order starting at Col A!
    ws.append(["Description", "Amount", "Posting Date", "Balance", "DB/CR", "Effective Date"])
    ws.append(["Trx Seg 2 A", 300000, "03/12/2026", 11200000, "DB", "03/12/2026"])
    ws.append(["Trx Seg 2 B", 450000, "04/12/2026", 11650000, "CR", "04/12/2026"])

    # Segment 3 (Row 12)
    ws.append(["Account Number: 00112233"])
    ws.append(["Posting Date", "Description", "Debit", "Credit", "Balance"])
    ws.append(["05/12/2026", "Trx Seg 3 Split Debit", 150000, None, 11500000])

    # Segment 4 (Row 15) — 4 repeated headers total!
    ws.append([])
    ws.append(["Posting Date", "Description", "Amount", "DB/CR", "Balance"])
    ws.append(["06/12/2026", "Trx Seg 4 Final", 100000, "CR", 11600000])

    wb.save(path)

    conv = process_statement_file(str(path), "repeated_reordered.xlsx", selected_sheets=["Statement"])
    assert conv.headers_found == 4
    assert conv.details[0].transaction_segments == 4
    assert conv.total_transactions == 6

    descs = [r.transaction_description for r in conv.rows]
    assert descs == [
        "Trx Seg 1 A",
        "Trx Seg 1 B",
        "Trx Seg 2 A",
        "Trx Seg 2 B",
        "Trx Seg 3 Split Debit",
        "Trx Seg 4 Final",
    ]
    # Verify headers themselves were NOT included as transactions
    assert all("Posting Date" not in d and "Description" not in d for d in descs)
    # Verify segment 3 split debit resolved properly
    assert conv.rows[4].db_cr == "DB"
    assert float(conv.rows[4].amount) == 150000.0
    # Verify segment 2 reordered mapping resolved properly
    assert conv.rows[2].posting_date == "03/12/2026"
    assert float(conv.rows[2].amount) == 300000.0
    assert conv.rows[2].db_cr == "DB"


def test_wrapped_description_continuation_across_repeated_header(app, tmp_path):
    """
    When Crystal Reports wraps the tail of the last transaction's description onto
    the first row after a repeated page header, stitch it cleanly without picking
    up 'Account Information' banner rows.
    """
    path = tmp_path / "wrapped_pagebreak.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Statement"

    ws.append(["Posting Date", "Transaction Description", "Amount", "DB/CR", "Balance"])
    ws.append([
        "01/12/2026",
        "TRANSFER DARI | PEMINDAHAN DARI 774360199711240 |",
        592022,
        "K",
        6093959,
    ])
    # Page break metadata block with Account Information
    ws.append(["Account Information"])
    ws.append(["Page 2"])
    # Repeated header
    ws.append(["Posting Date", "Transaction Description", "Amount", "DB/CR", "Balance"])
    # Wrapped description tail placed directly in Description column (col B)
    ws.append([
        None,
        "0000000000000000 209904526 011226 | 01122026 | 5 TRX | QRISPAYMENTREGULERH1 BAT1 KFA 0930 PALARA 20261201",
    ])
    ws.append([
        "01/12/2026",
        "TRANSFER DARI | PEMINDAHAN DARI 774360199711240 | 0000000000000000 209904525 011226 | 01122026 | 1 TRX | QRISPAYMENTREGULERH1 BAT1 KFA 907 LOA JAN 20261201",
        550337,
        "K",
        6644296,
    ])
    wb.save(path)

    conv = process_statement_file(str(path), "wrapped_pagebreak.xlsx", date_format_override="DD/MM/YYYY")
    assert conv.status == "Completed"
    assert conv.total_transactions == 2
    assert conv.warning_count == 0
    assert "Account Information" not in conv.rows[0].transaction_description
    assert "KFA 0930 PALARA" in conv.rows[0].transaction_description
    assert "209904526" in conv.rows[0].transaction_description
