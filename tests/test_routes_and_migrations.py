import io
import openpyxl
import xlwt
from sqlalchemy import create_engine, text

from database.db import BankProfile, ConversionHistory, db, init_db
from modules.transaction_processor import process_statement_file


def test_xls_end_to_end_conversion(app, tmp_path):
    p = tmp_path / "bank97.xls"
    wb = xlwt.Workbook()
    ws = wb.add_sheet("Mutasi")
    ws.write(0, 0, "Rekening Koran")
    ws.write(2, 1, "Tanggal Transaksi")
    ws.write(2, 2, "Keterangan")
    ws.write(2, 3, "Mutasi")
    ws.write(2, 4, "DB/CR")
    ws.write(2, 5, "Saldo")
    ws.write(3, 1, "01/12/2026")
    ws.write(3, 2, "Pembayaran Listrik")
    ws.write(3, 3, "350.000,00")
    ws.write(3, 4, "DB")
    ws.write(3, 5, "4.650.000,00")
    wb.save(str(p))

    conv = process_statement_file(str(p), "bank97.xls", date_format_override="DD/MM/YYYY", amount_format_override="id")
    assert conv.total_transactions == 1
    assert float(conv.rows[0].amount) == 350000.0
    assert conv.rows[0].db_cr == "DB"


def test_manual_mapping_reprocess_history_and_settings_routes(app, client, tmp_path):
    # Upload file with non-standard header names that require manual mapping
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "CustomSheet"
    ws.append(["ColTgl", "ColUraian", "ColNilai", "ColJenis"])
    ws.append(["03/04/2026", "Pembelian ATK", "125000", "DB"])
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    r_up = client.post(
        "/upload",
        data={"files": (buf, "custom.xlsx")},
        content_type="multipart/form-data",
        follow_redirects=False,
    )
    assert r_up.status_code == 302
    ws_sel_url = r_up.headers["Location"]
    batch_uuid = ws_sel_url.rsplit("/", 1)[-1]

    # Choose Manual Mapping from worksheet selection
    r_sel = client.post(
        ws_sel_url,
        data={"sheets_0": ["CustomSheet"], "action": "manual_mapping"},
        follow_redirects=False,
    )
    assert r_sel.status_code == 302
    map_url = r_sel.headers["Location"]
    assert f"/mapping/{batch_uuid}" in map_url

    r_map_get = client.get(map_url)
    assert r_map_get.status_code == 200
    assert b"ColTgl" in r_map_get.data

    # Submit Manual Column Mapping & save as new Bank Profile
    r_map_post = client.post(
        map_url,
        data={
            "source_header[]": ["ColTgl", "ColUraian", "ColNilai", "ColJenis"],
            "target_header[]": ["Posting Date", "Transaction Description", "Amount", "DB/CR"],
            "aliases_col[]": ["", "", "", ""],
            "required_col[]": ["0", "1", "2"],
            "date_format": "auto",
            "amount_format": "id",
            "save_as_profile": "on",
            "new_bank_name": "Bank Custom Test",
            "new_profile_name": "Custom Test Profile",
        },
        follow_redirects=False,
    )
    assert r_map_post.status_code == 302
    prev_url = r_map_post.headers["Location"]
    conv_id = int(prev_url.rsplit("/", 1)[-1])

    # Ambiguous date 03/04/2026 in auto mode should be Review Required
    conv = db.session.get(ConversionHistory, conv_id)
    assert conv.status == "Review Required"
    assert db.session.query(BankProfile).filter_by(bank_name="Bank Custom Test").count() == 1

    # Confirm date format via reprocess route
    r_reproc = client.post(
        f"/preview/{conv_id}/reprocess",
        data={"date_format": "DD/MM/YYYY", "amount_format": "id", "bank_name": "Bank Custom Test"},
        follow_redirects=False,
    )
    assert r_reproc.status_code == 302
    db.session.expire_all()
    conv_after = db.session.get(ConversionHistory, conv_id)
    assert conv_after.status == "Completed"
    assert conv_after.rows[0].posting_date == "03/04/2026"

    # Settings update
    r_set = client.post(
        "/settings",
        data={
            "action": "save_settings",
            "file_retention_days": "14",
            "max_upload_size_mb": "25",
            "default_date_format": "DD/MM/YYYY",
            "default_amount_format": "id",
            "require_review_warning": "on",
        },
        follow_redirects=False,
    )
    assert r_set.status_code == 302

    # History delete
    r_del = client.post(f"/history/{conv_id}/delete", follow_redirects=False)
    assert r_del.status_code == 302
    assert db.session.get(ConversionHistory, conv_id) is None


def test_legacy_header_row_migration_compatibility(tmp_path):
    db_path = tmp_path / "legacy.db"
    uri = f"sqlite:///{db_path.as_posix()}"
    engine = create_engine(uri)
    with engine.begin() as conn:
        conn.execute(text("""
            CREATE TABLE bank_profiles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                bank_name VARCHAR(120) NOT NULL,
                profile_name VARCHAR(120) NOT NULL,
                description TEXT DEFAULT '',
                header_mapping TEXT NOT NULL,
                date_format VARCHAR(32) NOT NULL DEFAULT 'auto',
                amount_format VARCHAR(32) NOT NULL DEFAULT 'auto',
                debit_credit_rules TEXT NOT NULL DEFAULT '{}',
                sheet_name VARCHAR(120) DEFAULT '',
                profile_signature VARCHAR(128) DEFAULT '',
                header_row INTEGER DEFAULT 5,
                is_default BOOLEAN NOT NULL DEFAULT 0,
                is_active BOOLEAN NOT NULL DEFAULT 1,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
            )
        """))
        conn.execute(
            text("""
                INSERT INTO bank_profiles (bank_name, profile_name, header_mapping, header_row)
                VALUES ('Legacy Bank', 'Legacy Format', :hm, 5)
            """),
            {"hm": '{"headers":[{"source_name":"Date","target_name":"Posting Date","required":true}]}'},
        )
    engine.dispose()

    init_db(uri, seed_defaults=False)
    prof = db.session.query(BankProfile).filter_by(bank_name="Legacy Bank").first()
    assert prof is not None
    assert prof.get_header_config()["header_detection"]["mode"] == "automatic"
    db.remove_session()
