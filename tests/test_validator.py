import openpyxl

from modules.transaction_processor import process_statement_file


def test_uncertain_db_cr_and_unrecognized_rows_flagged_for_review(app, tmp_path):
    p = tmp_path / "review_cases.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Posting Date", "Description", "Amount"])
    # Positive unsigned amount with NO DB/CR column and NO negative examples -> must flag Warning!
    ws.append(["15/12/2026", "Unclassified Transaction", 500000])
    # Potential transaction: has amount but missing date
    ws.append(["", "Orphan Amount Row", 250000])
    # Non-transaction footer row
    ws.append(["Total Mutasi", "", ""])
    wb.save(p)

    conv = process_statement_file(str(p), "review_cases.xlsx", date_format_override="DD/MM/YYYY")
    assert conv.status == "Review Required"
    assert conv.total_transactions == 2
    assert conv.warning_count == 2
    assert conv.rows[0].db_cr == ""
    assert conv.rows[1].row_classification == "Potential Transaction"
    # Footer row filtered into non_transaction_rows
    assert conv.details[0].non_transaction_rows >= 1
