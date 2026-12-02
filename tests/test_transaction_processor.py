import csv
from datetime import datetime
import openpyxl

from modules.transaction_processor import process_statement_file


def test_indonesian_and_international_numbers_and_dates(app, tmp_path):
    # Indonesian format: 1.000.000,00 and DD-MM-YYYY
    p_id = tmp_path / "indo.xlsx"
    wb1 = openpyxl.Workbook()
    ws1 = wb1.active
    ws1.append(["Posting Date", "Description", "Amount", "DB/CR", "Balance"])
    ws1.append(["15-12-2026", "Pembayaran Vendor", "1.250.000,50", "DB", "8.749.999,50"])
    ws1.append(["2026-12-16", "Penerimaan Piutang", "2.500.000,00", "CR", "11.249.999,50"])
    wb1.save(p_id)

    conv_id = process_statement_file(str(p_id), "indo.xlsx", amount_format_override="id")
    assert conv_id.total_transactions == 2
    assert conv_id.rows[0].posting_date == "15/12/2026"
    assert float(conv_id.rows[0].amount) == 1250000.50
    assert float(conv_id.rows[0].balance) == 8749999.50
    assert conv_id.rows[1].posting_date == "16/12/2026"
    assert float(conv_id.rows[1].amount) == 2500000.00

    # International format: 1,000,000.00 and MM/DD/YYYY + Excel native datetime + negative/parens
    p_intl = tmp_path / "intl.xlsx"
    wb2 = openpyxl.Workbook()
    ws2 = wb2.active
    ws2.append(["Posting Date", "Description", "Amount", "Balance"])
    ws2.append(["12/25/2026", "Wire Fee", "(1,250.75)", "98,749.25"])
    ws2.append([datetime(2026, 12, 26), "Deposit", 5000.00, 103749.25])
    wb2.save(p_intl)

    conv_intl = process_statement_file(str(p_intl), "intl.xlsx", date_format_override="MM/DD/YYYY", amount_format_override="intl")
    assert conv_intl.rows[0].posting_date == "25/12/2026"
    assert float(conv_intl.rows[0].amount) == 1250.75
    assert conv_intl.rows[0].db_cr == "DB"
    assert conv_intl.rows[1].posting_date == "26/12/2026"
    assert conv_intl.rows[1].db_cr == "CR"


def test_ambiguous_date_flagged_for_confirmation(app, tmp_path):
    p = tmp_path / "ambig.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Posting Date", "Description", "Amount", "DB/CR"])
    ws.append(["03/04/2026", "Ambiguous Date Payment", 500000, "DB"])
    wb.save(p)

    conv = process_statement_file(str(p), "ambig.xlsx", date_format_override="auto")
    assert conv.warning_count == 1
    assert conv.status == "Review Required"
    assert any("ambigu" in m.lower() for m in conv.rows[0].get_validation_messages())


def test_duplicate_identical_transactions_preserved_and_audited(app, tmp_path):
    p = tmp_path / "identical.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Posting Date", "Description", "Amount", "DB/CR"])
    ws.append(["01/12/2026", "ATM Withdrawal", 500000, "DB"])
    ws.append(["01/12/2026", "ATM Withdrawal", 500000, "DB"])
    wb.save(p)

    conv = process_statement_file(str(p), "identical.xlsx", date_format_override="DD/MM/YYYY")
    assert conv.total_transactions == 2
    assert float(conv.total_debit_amount) == 1000000.0
    audits = [r.audit for r in conv.rows]
    assert audits[0].source_row == 2
    assert audits[1].source_row == 3
    assert audits[0].source_file == "identical.xlsx"


def test_missing_optional_columns_and_account_word_in_description(app, tmp_path):
    p = tmp_path / "minimal_cols.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Posting Date", "Description", "Amount", "DB/CR"])
    ws.append(["01/12/2026", "Account Maintenance Fee", 25000, "DB"])
    ws.append(["02/12/2026", "Statement Printing Charge", 15000, "DB"])
    wb.save(p)

    conv = process_statement_file(str(p), "minimal_cols.xlsx", date_format_override="DD/MM/YYYY")
    assert conv.total_transactions == 2
    assert conv.rows[0].branch == ""
    assert conv.rows[0].journal == ""
    assert conv.rows[0].effective_date == ""
    assert conv.rows[0].balance is None
    assert conv.rows[0].transaction_description == "Account Maintenance Fee"
    assert conv.rows[1].transaction_description == "Statement Printing Charge"


def test_empty_transactions_after_header_and_selective_sheets(app, tmp_path):
    p = tmp_path / "sheets.xlsx"
    wb = openpyxl.Workbook()
    ws1 = wb.active
    ws1.title = "EmptyTrx"
    ws1.append(["Posting Date", "Description", "Amount", "DB/CR"])

    ws2 = wb.create_sheet("ValidSheet")
    ws2.append(["Posting Date", "Description", "Amount", "DB/CR"])
    ws2.append(["01/12/2026", "Valid Row", 100000, "CR"])

    ws3 = wb.create_sheet("UnselectedSheet")
    ws3.append(["Posting Date", "Description", "Amount", "DB/CR"])
    ws3.append(["02/12/2026", "Should Not Appear", 999999, "CR"])
    wb.save(p)

    conv = process_statement_file(str(p), "sheets.xlsx", selected_sheets=["EmptyTrx", "ValidSheet"], date_format_override="DD/MM/YYYY")
    assert conv.worksheets_processed == 2
    assert conv.total_transactions == 1
    assert conv.rows[0].transaction_description == "Valid Row"


def test_csv_processing_end_to_end(app, tmp_path):
    p = tmp_path / "bank.csv"
    with open(p, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["Transaction Date", "Details", "Debit", "Credit", "Running Balance"])
        w.writerow(["01/12/2026", "Transfer Supplier", "500000", "", "9500000"])
        w.writerow(["02/12/2026", "Customer Deposit", "", "2000000", "11500000"])

    conv = process_statement_file(str(p), "bank.csv", date_format_override="DD/MM/YYYY")
    assert conv.total_transactions == 2
    assert conv.debit_count == 1
    assert conv.credit_count == 1
    assert float(conv.total_debit_amount) == 500000.0
    assert float(conv.total_credit_amount) == 2000000.0


def test_merged_cells_and_indonesian_k_d_tokens(app, tmp_path):
    """Simulate Crystal Reports / BNI layout with shifted merged headers/data and D/K tokens."""
    p = tmp_path / "merged_bni.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "AccountStatement"

    # Header row at row 2 with merged column spans
    ws.cell(row=2, column=4, value="Posting Date")
    ws.cell(row=2, column=5, value="Effective Date")
    ws.merge_cells(start_row=2, start_column=5, end_row=2, end_column=8)
    ws.cell(row=2, column=9, value="Transaction Description")
    ws.merge_cells(start_row=2, start_column=9, end_row=2, end_column=12)
    ws.cell(row=2, column=13, value="Amount")
    ws.cell(row=2, column=14, value="DB/CR")

    # Data row at row 3 with slightly shifted merged data spans (col 2..5 and 6..9)
    ws.cell(row=3, column=2, value="01/11/2026")
    ws.merge_cells(start_row=3, start_column=2, end_row=3, end_column=5)
    ws.cell(row=3, column=6, value="02/11/2026")
    ws.merge_cells(start_row=3, start_column=6, end_row=3, end_column=9)
    ws.cell(row=3, column=9, value=None)  # Wait: col 9 is occupied by col 6..9 merge; put desc in col 10..12
    ws.unmerge_cells(start_row=3, start_column=6, end_row=3, end_column=9)
    ws.merge_cells(start_row=3, start_column=6, end_row=3, end_column=8)
    ws.cell(row=3, column=9, value="PEMINDAHAN DARI REKENING")
    ws.merge_cells(start_row=3, start_column=9, end_row=3, end_column=12)
    ws.cell(row=3, column=13, value=45026.0)
    ws.cell(row=3, column=14, value="K")

    # Metadata block with wide merged page number spanning Description + Amount
    ws.cell(row=4, column=2, value="Account Information")
    ws.cell(row=5, column=10, value=2.0)
    ws.merge_cells(start_row=5, start_column=10, end_row=5, end_column=13)
    ws.cell(row=6, column=2, value="Page :")

    wb.save(p)

    conv = process_statement_file(str(p), "merged_bni.xlsx", date_format_override="DD/MM/YYYY")
    assert conv.status == "Completed"
    assert conv.total_transactions == 1
    assert conv.valid_count == 1
    assert conv.rows[0].posting_date == "01/11/2026"
    assert conv.rows[0].effective_date == "02/11/2026"
    assert conv.rows[0].transaction_description == "PEMINDAHAN DARI REKENING"
    assert float(conv.rows[0].amount) == 45026.0
    assert conv.rows[0].db_cr == "CR"

