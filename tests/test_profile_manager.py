import openpyxl

from database.migrations.runner import DEFAULT_PROFILES, run_migrations
from database.db import db
from modules.file_reader import read_statement_file
from modules.profile_manager import create_profile, delete_profile, duplicate_profile, list_profiles, match_profiles_for_sheet, update_profile


def test_profile_crud_and_recognition(app, tmp_path):
    # Seed defaults explicitly for test app
    run_migrations(db, seed_defaults=True)
    profiles = list_profiles()
    assert len(profiles) >= len(DEFAULT_PROFILES)

    # Create custom bank profile
    prof, err = create_profile(
        {
            "bank_name": "Bank Nusantara",
            "profile_name": "Nusantara Giro",
            "description": "Custom test profile",
            "date_format": "DD/MM/YYYY",
            "amount_format": "id",
            "debit_credit_rules": {"mode": "db_cr_column"},
            "header_mapping": {
                "headers": [
                    {"source_name": "Tgl Mutasi", "target_name": "Posting Date", "required": True, "enabled": True, "aliases": []},
                    {"source_name": "Berita Transaksi", "target_name": "Transaction Description", "required": True, "enabled": True, "aliases": []},
                    {"source_name": "Nominal", "target_name": "Amount", "required": True, "enabled": True, "aliases": []},
                    {"source_name": "DK", "target_name": "DB/CR", "required": False, "enabled": True, "aliases": []},
                ],
                "header_detection": {"mode": "automatic", "allow_repeated_headers": True},
            },
        }
    )
    assert err == ""
    assert prof is not None

    # Matching file for saved profile
    p_match = tmp_path / "nusantara.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Tgl Mutasi", "Berita Transaksi", "Nominal", "DK"])
    ws.append(["15/12/2026", "Transfer Masuk", "1.000.000,00", "CR"])
    wb.save(p_match)

    sheet = read_statement_file(str(p_match))[0]
    matches = match_profiles_for_sheet(sheet, [prof])
    assert matches[0]["is_confident"] is True
    assert matches[0]["confidence"] >= 80.0

    # Unknown / significantly changed file should trigger warning
    p_changed = tmp_path / "unknown_fmt.xlsx"
    wb2 = openpyxl.Workbook()
    ws2 = wb2.active
    ws2.append(["Unknown Col A", "Unknown Col B", "Unknown Col C"])
    ws2.append(["foo", "bar", "baz"])
    wb2.save(p_changed)

    sheet2 = read_statement_file(str(p_changed))[0]
    matches2 = match_profiles_for_sheet(sheet2, [prof])
    assert matches2[0]["is_confident"] is False
    assert matches2[0]["structure_warning"] is True

    # Duplicate, update, delete
    dup = duplicate_profile(prof.id)
    assert dup is not None and "(Copy)" in dup.profile_name
    updated, u_err = update_profile(dup.id, {"bank_name": "Bank Nusantara Updated"})
    assert u_err == "" and updated.bank_name == "Bank Nusantara Updated"
    assert delete_profile(dup.id) is True
