import csv
import openpyxl
import xlwt
import pytest

from modules.file_reader import FileReadError, get_workbook_summary, read_statement_file


def test_read_xlsx_and_multi_sheet(tmp_path):
    path = tmp_path / "multi.xlsx"
    wb = openpyxl.Workbook()
    ws1 = wb.active
    ws1.title = "Mutasi"
    ws1.append(["Posting Date", "Description", "Amount", "DB/CR"])
    ws1.append(["01/12/2026", "Transfer A", 500000, "DB"])

    ws2 = wb.create_sheet("Summary")
    ws2.append(["Account Summary", "Total"])
    ws2.append(["Debit", 500000])
    wb.save(path)

    sheets = read_statement_file(str(path))
    assert len(sheets) == 2
    assert sheets[0].name == "Mutasi"
    assert sheets[1].name == "Summary"
    assert sheets[0].max_row == 2
    assert sheets[0].rows[1].cells[3].value == 500000

    summary = get_workbook_summary(str(path))
    assert len(summary) == 2
    assert summary[0]["non_empty_rows"] == 2


def test_read_xls_legacy_format(tmp_path):
    path = tmp_path / "legacy.xls"
    wb = xlwt.Workbook()
    ws = wb.add_sheet("Statement")
    ws.write(0, 0, "Posting Date")
    ws.write(0, 1, "Description")
    ws.write(0, 2, "Amount")
    ws.write(1, 0, "02/12/2026")
    ws.write(1, 1, "Pembayaran Tagihan")
    ws.write(1, 2, 250000)
    wb.save(str(path))

    sheets = read_statement_file(str(path))
    assert len(sheets) == 1
    assert sheets[0].name == "Statement"
    assert sheets[0].rows[1].cells[2].display_value == "Pembayaran Tagihan"
    assert float(sheets[0].rows[1].cells[3].value) == 250000.0


def test_read_csv_semicolon_and_comma(tmp_path):
    path = tmp_path / "stmt.csv"
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh, delimiter=";")
        writer.writerow(["Posting Date", "Keterangan", "Nominal", "DB/CR"])
        writer.writerow(["03/12/2026", "Setoran Tunai", "1.500.000,00", "CR"])

    sheets = read_statement_file(str(path))
    assert len(sheets) == 1
    assert sheets[0].name == "CSV"
    assert sheets[0].rows[1].cells[2].display_value == "Setoran Tunai"


def test_unsupported_extension_raises(tmp_path):
    path = tmp_path / "bad.txt"
    path.write_text("hello")
    with pytest.raises(FileReadError):
        read_statement_file(str(path))
