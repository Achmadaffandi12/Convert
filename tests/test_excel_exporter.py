import csv
import io
import openpyxl

from config import MASTER_TEMPLATE_HEADERS
from modules.excel_exporter import export_to_csv, export_to_excel, export_validation_report
from modules.transaction_processor import process_statement_file


def test_excel_csv_and_validation_report_exports(app, tmp_path):
    p = tmp_path / "src.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Posting Date", "Effective Date", "Branch", "Journal", "Description", "Amount", "DB/CR", "Balance"])
    ws.append(["01/12/2026", "01/12/2026", "001", "TRF", "Transfer Payment", 500000, "DB", 9500000])
    ws.append(["02/12/2026", "02/12/2026", "001", "TRF", "Incoming Transfer", 2000000, "CR", 11500000])
    wb.save(p)

    conv = process_statement_file(str(p), "src.xlsx", bank_name_override="Bank Test", date_format_override="DD/MM/YYYY")

    # Export Excel
    out_xlsx = export_to_excel(conv, str(tmp_path))
    wb_out = openpyxl.load_workbook(out_xlsx)
    ws_out = wb_out.active
    headers = [ws_out.cell(row=1, column=i).value or "" for i in range(1, 10)]
    assert headers == MASTER_TEMPLATE_HEADERS
    assert ws_out.max_column == 9
    assert ws_out.cell(row=1, column=4).value in (None, "")
    assert ws_out.cell(row=2, column=4).value in (None, "")
    assert ws_out.cell(row=2, column=1).value == "01/12/2026"
    assert ws_out.cell(row=2, column=7).value == 500000.0
    assert ws_out.cell(row=2, column=8).value == "DB"
    assert ws_out.cell(row=2, column=9).value == 9500000.0
    assert ws_out.freeze_panes == "A2"
    assert ws_out.auto_filter.ref == "A1:I3"
    assert ws_out.cell(row=1, column=1).font.bold is True
    wb_out.close()

    # Export CSV
    out_csv = export_to_csv(conv, str(tmp_path))
    with open(out_csv, "r", encoding="utf-8-sig") as fh:
        rows = list(csv.reader(fh))
    assert rows[0] == MASTER_TEMPLATE_HEADERS
    assert len(rows) == 3
    assert rows[1][3] == ""

    # Export Validation Report
    out_rep = export_validation_report(conv, str(tmp_path))
    wb_rep = openpyxl.load_workbook(out_rep)
    assert set(wb_rep.sheetnames) == {"Detection Summary", "Header Details", "Transaction Audit"}
    wb_rep.close()


def test_flask_routes_end_to_end(app, client, tmp_path):
    # Create an xlsx file in memory
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Mutasi"
    ws.append(["Info Rekening 001"])
    ws.append(["Posting Date", "Description", "Amount", "DB/CR", "Balance"])
    ws.append(["15/12/2026", "Transfer Masuk", 1500000, "CR", 5500000])
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    # 1. Dashboard loads
    r_dash = client.get("/")
    assert r_dash.status_code == 200

    # 2. Upload file
    r_up = client.post(
        "/upload",
        data={"files": (buf, "mutasi_test.xlsx")},
        content_type="multipart/form-data",
        follow_redirects=False,
    )
    assert r_up.status_code == 302
    ws_sel_url = r_up.headers["Location"]
    assert "/worksheet-selection/" in ws_sel_url

    # 3. Worksheet selection page
    r_ws = client.get(ws_sel_url)
    assert r_ws.status_code == 200
    assert b"Mutasi" in r_ws.data

    # 4. Process selected worksheet
    r_proc = client.post(
        ws_sel_url,
        data={
            "sheets_0": ["Mutasi"],
            "date_format_0": "DD/MM/YYYY",
            "amount_format_0": "auto",
            "bank_name_0": "Bank Demo",
            "action": "process",
        },
        follow_redirects=False,
    )
    assert r_proc.status_code == 302
    prev_url = r_proc.headers["Location"]
    assert "/preview/" in prev_url

    # 5. Preview page & Export Excel
    r_prev = client.get(prev_url)
    assert r_prev.status_code == 200
    assert b"Transfer Masuk" in r_prev.data

    r_exp = client.get(prev_url + "/export/xlsx")
    assert r_exp.status_code == 200

    # 6. History, Profiles, Header Config, Settings load cleanly
    assert client.get("/history").status_code == 200
    assert client.get("/profiles").status_code == 200
    assert client.get("/header-configuration").status_code == 200
    assert client.get("/settings").status_code == 200


def test_pipe_split_columns_after_transaction_description(app, client, tmp_path):
    # 1. Structured BNI-style pipe descriptions with varying segment counts (1, 3, 5, 6)
    p = tmp_path / "pipe_desc.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Posting Date", "Effective Date", "Branch", "Journal", "Transaction Description", "Amount", "DB/CR", "Balance"])
    ws.append([
        "01/11/2026",
        "01/11/2026",
        "Unit E-Banking",
        "242793",
        "TRANSFER DARI | PEMINDAHAN DARI 774360289401025 | KF 0361 BONTANG | OTOPAY KD 01/11/26 209175900 | 0000000833678739",
        178200,
        "K",
        1153200,
    ])
    ws.append([
        "26/11/2026",
        "26/11/2026",
        "Unit E-Banking",
        "300111",
        "TRANSFER DARI | PEMINDAHAN DARI 774360199711240 | 0000000000000000 209904517 261126 | 26112026 | 15 TRX | QRISPAYMENTREGULERH1 BAT1 QR KF 0361 BONT 20261126",
        500000,
        "K",
        1653200,
    ])
    ws.append([
        "30/11/2026",
        "30/11/2026",
        "TBS",
        "956409",
        "TRANSFER KE | PEMINDAHAN KE 899000799 KIMIA FARMA APOTEK | Cash Pool D:833678739 K:899000799",
        35502056,
        "D",
        1000000,
    ])
    ws.append(["01/11/2026", "01/11/2026", "INTERNAL", "937954", "BIAYA ADM REK", 25000, "D", 975000])
    wb.save(p)

    conv = process_statement_file(str(p), "pipe_desc.xlsx", date_format_override="DD/MM/YYYY")

    out_split = export_to_excel(conv, str(tmp_path))
    wb_s = openpyxl.load_workbook(out_split)
    ws_s = wb_s.active
    headers_s = [ws_s.cell(row=1, column=i).value or "" for i in range(1, ws_s.max_column + 1)]
    assert headers_s == [
        "Posting Date", "Effective Date", "Branch", "", "Journal", "Transaction Description",
        "Trx Type", "Source / Target", "Outlet", "Channel / Info", "MID", "Ref / Batch",
        "Amount", "DB/CR", "Balance",
    ]
    # Row 2 (5-part OTOPAY KD): default dbcr_fmt='raw' preserves 'K'
    assert ws_s.cell(row=2, column=7).value == "TRANSFER DARI"
    assert ws_s.cell(row=2, column=8).value == "PEMINDAHAN DARI 774360289401025"
    assert ws_s.cell(row=2, column=9).value == "KF 0361 BONTANG"
    assert ws_s.cell(row=2, column=10).value == "OTOPAY KD 01/11/26"
    assert ws_s.cell(row=2, column=11).value == "209175900"
    assert ws_s.cell(row=2, column=12).value == "0000000833678739"
    assert ws_s.cell(row=2, column=13).value == 178200.0
    assert ws_s.cell(row=2, column=14).value == "K"

    # Row 3 (6-part QRIS): Outlet & MID aligned, Ref / Batch has NO '|'
    assert ws_s.cell(row=3, column=9).value == "KF 0361 BONT"
    assert ws_s.cell(row=3, column=11).value == "209904517"
    assert "QRISPAYMENTREGULERH1" in ws_s.cell(row=3, column=10).value
    assert "|" not in (ws_s.cell(row=3, column=12).value or "")

    # Row 4 (3-part Cash Pool): KIMIA FARMA APOTEK placed into Outlet, no Counterparty column
    assert ws_s.cell(row=4, column=7).value == "TRANSFER KE"
    assert ws_s.cell(row=4, column=8).value == "PEMINDAHAN KE 899000799"
    assert ws_s.cell(row=4, column=9).value == "KIMIA FARMA APOTEK"
    assert ws_s.cell(row=4, column=10).value == "Cash Pool D:833678739 K:899000799"
    assert ws_s.cell(row=4, column=14).value == "D"

    # Row 5 (1-part BIAYA ADM REK)
    assert ws_s.cell(row=5, column=7).value == "BIAYA ADM REK"
    assert ws_s.cell(row=5, column=14).value == "D"
    wb_s.close()

    # Standard DB/CR mode outputs DB / CR
    out_std_dc = export_to_excel(conv, str(tmp_path), dbcr_fmt="standard")
    wb_r = openpyxl.load_workbook(out_std_dc)
    ws_r = wb_r.active
    assert ws_r.cell(row=2, column=14).value == "CR"
    assert ws_r.cell(row=4, column=14).value == "DB"
    wb_r.close()

    # Strict 9-column mode when split_desc=False
    out_strict = export_to_excel(conv, str(tmp_path), split_desc=False)
    wb_9 = openpyxl.load_workbook(out_strict)
    ws_9 = wb_9.active
    assert ws_9.max_column == 9
    assert [ws_9.cell(row=1, column=i).value or "" for i in range(1, 10)] == MASTER_TEMPLATE_HEADERS
    wb_9.close()

    # Preview page defaults to raw D/K and renders Outlet/MID; dbcr_fmt=standard switches to DB/CR
    resp = client.get(f"/preview/{conv.id}")
    assert resp.status_code == 200
    assert b">Outlet<" in resp.data
    assert b">MID<" in resp.data
    assert b"Counterparty" not in resp.data
    assert b"209175900" in resp.data
    assert b"209904517" in resp.data
    assert b">K<" in resp.data
    assert b">D<" in resp.data

    resp_std = client.get(f"/preview/{conv.id}?dbcr_fmt=standard")
    assert resp_std.status_code == 200
    assert b">CR<" in resp_std.data
    assert b">DB<" in resp_std.data

    # 2. Generic non-bank pipe descriptions still fall back to Desc 1..Desc N
    p_gen = tmp_path / "generic_pipe.xlsx"
    wb_g = openpyxl.Workbook()
    ws_g = wb_g.active
    ws_g.append(["Posting Date", "Description", "Amount", "DB/CR"])
    ws_g.append(["01/12/2026", "ALPHA | BETA | GAMMA", 10000, "DB"])
    wb_g.save(p_gen)
    conv_g = process_statement_file(str(p_gen), "generic_pipe.xlsx", date_format_override="DD/MM/YYYY")
    out_gen = export_to_excel(conv_g, str(tmp_path))
    wb_go = openpyxl.load_workbook(out_gen)
    ws_go = wb_go.active
    assert [ws_go.cell(1, i).value or "" for i in range(1, ws_go.max_column + 1)][6:9] == ["Desc 1", "Desc 2", "Desc 3"]
    wb_go.close()

