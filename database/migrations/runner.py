import hashlib
import json
from sqlalchemy import inspect, text


def compute_profile_signature(headers_list: list) -> str:
    tokens = sorted(
        {
            (item.get("target_name") or "").strip().lower()
            for item in headers_list
            if item.get("target_name")
        }
    )
    return hashlib.sha256("|".join(tokens).encode("utf-8")).hexdigest()[:16]


DEFAULT_SETTINGS = [
    ("file_retention_days", "30", "Jumlah hari penyimpanan file sementara upload & export"),
    ("max_upload_size_mb", "50", "Batas maksimum ukuran file unggahan (MB)"),
    ("auto_cleanup_uploads", "true", "Bersihkan file unggahan sementara yang kedaluwarsa secara otomatis"),
    ("default_date_format", "auto", "Format tanggal default saat profil diset ke otomatis"),
    ("default_amount_format", "auto", "Format nominal default saat profil diset ke otomatis"),
    ("require_review_warning", "true", "Tampilkan peringatan sebelum export jika ada transaksi Warning/Error"),
    ("multi_user_auth_enabled", "false", "Status kesiapan pembatasan akses multi-user"),
]


DEFAULT_PROFILES = [
    {
        "bank_name": "Standard Corporate Bank",
        "profile_name": "Standard Single-Amount + DB/CR",
        "description": "Format standar dengan satu kolom Amount dan kolom penanda DB/CR serta saldo.",
        "date_format": "auto",
        "amount_format": "auto",
        "debit_credit_rules": {"mode": "db_cr_column", "debit_tokens": ["DB", "DR", "D", "DEBIT", "DEBET"], "credit_tokens": ["CR", "KR", "C", "K", "CREDIT", "KREDIT"]},
        "sheet_name": "",
        "is_default": True,
        "is_active": True,
        "headers": [
            {"source_name": "Posting Date", "target_name": "Posting Date", "required": True, "enabled": True, "aliases": ["Transaction Date", "Trx Date", "Tanggal Transaksi", "Tgl Transaksi", "Date", "Tanggal"]},
            {"source_name": "Effective Date", "target_name": "Effective Date", "required": False, "enabled": True, "aliases": ["Value Date", "Valuta Date", "Tgl Efektif", "Effective"]},
            {"source_name": "Branch", "target_name": "Branch", "required": False, "enabled": True, "aliases": ["Branch Code", "Kode Cabang", "Cabang", "CBG"]},
            {"source_name": "Journal", "target_name": "Journal", "required": False, "enabled": True, "aliases": ["Journal Code", "Transaction Code", "Kode Jurnal", "Ref", "Reference"]},
            {"source_name": "Description", "target_name": "Transaction Description", "required": True, "enabled": True, "aliases": ["Transaction Description", "Transaction Details", "Keterangan", "Deskripsi", "Uraian", "Narrative", "Details", "Remark"]},
            {"source_name": "Amount", "target_name": "Amount", "required": True, "enabled": True, "aliases": ["Transaction Amount", "Nominal", "Jumlah", "Mutasi", "Value"]},
            {"source_name": "DB/CR", "target_name": "DB/CR", "required": False, "enabled": True, "aliases": ["DR/CR", "Type", "D/C", "Mutasi Type", "Tipe", "Indicator"]},
            {"source_name": "Balance", "target_name": "Balance", "required": False, "enabled": True, "aliases": ["Running Balance", "Saldo", "Ending Balance", "Saldo Akhir"]},
        ],
    },
    {
        "bank_name": "Bank BCA (Indonesia)",
        "profile_name": "BCA Mutasi Rekening (Indonesia)",
        "description": "Format mutasi rekening bergaya Indonesia dengan Tanggal, Keterangan, Cabang, Mutasi, DB/CR, dan Saldo.",
        "date_format": "DD/MM/YYYY",
        "amount_format": "id",
        "debit_credit_rules": {"mode": "db_cr_column", "debit_tokens": ["DB", "DEBET", "DEBIT", "D"], "credit_tokens": ["CR", "KREDIT", "CREDIT", "C"]},
        "sheet_name": "Mutasi",
        "is_default": False,
        "is_active": True,
        "headers": [
            {"source_name": "Tanggal Transaksi", "target_name": "Posting Date", "required": True, "enabled": True, "aliases": ["Tanggal", "Tgl", "Date", "Posting Date"]},
            {"source_name": "Cabang", "target_name": "Branch", "required": False, "enabled": True, "aliases": ["CBG", "Kode Cabang", "Branch"]},
            {"source_name": "Keterangan", "target_name": "Transaction Description", "required": True, "enabled": True, "aliases": ["Deskripsi", "Uraian", "Berita", "Description"]},
            {"source_name": "Mutasi", "target_name": "Amount", "required": True, "enabled": True, "aliases": ["Jumlah", "Nominal", "Amount"]},
            {"source_name": "DB/CR", "target_name": "DB/CR", "required": False, "enabled": True, "aliases": ["Tipe", "Jenis", "DR/CR"]},
            {"source_name": "Saldo", "target_name": "Balance", "required": False, "enabled": True, "aliases": ["Balance", "Saldo Akhir"]},
        ],
    },
    {
        "bank_name": "Bank Mandiri / BRI / BNI",
        "profile_name": "Split Debit & Credit Columns",
        "description": "Format rekening koran dengan kolom Debit dan Credit terpisah.",
        "date_format": "DD/MM/YYYY",
        "amount_format": "id",
        "debit_credit_rules": {"mode": "split_columns"},
        "sheet_name": "Statement",
        "is_default": False,
        "is_active": True,
        "headers": [
            {"source_name": "Posting Date", "target_name": "Posting Date", "required": True, "enabled": True, "aliases": ["Tanggal Posting", "Transaction Date", "Date", "Tanggal"]},
            {"source_name": "Effective Date", "target_name": "Effective Date", "required": False, "enabled": True, "aliases": ["Value Date", "Tanggal Valuta", "Tanggal Efektif"]},
            {"source_name": "Branch Code", "target_name": "Branch", "required": False, "enabled": True, "aliases": ["Branch", "Cabang", "Kode Cabang"]},
            {"source_name": "Journal No", "target_name": "Journal", "required": False, "enabled": True, "aliases": ["Journal", "Ref No", "Reference", "Kode Transaksi"]},
            {"source_name": "Transaction Description", "target_name": "Transaction Description", "required": True, "enabled": True, "aliases": ["Description", "Keterangan", "Remark", "Uraian", "Transaction Details"]},
            {"source_name": "Debit", "target_name": "Debit Amount", "required": False, "enabled": True, "aliases": ["Debet", "Debit Amount", "Mutasi Debet", "DR", "Withdrawal"]},
            {"source_name": "Credit", "target_name": "Credit Amount", "required": False, "enabled": True, "aliases": ["Kredit", "Credit Amount", "Mutasi Kredit", "CR", "Deposit"]},
            {"source_name": "Balance", "target_name": "Balance", "required": False, "enabled": True, "aliases": ["Saldo", "Running Balance", "Ending Balance"]},
        ],
    },
    {
        "bank_name": "International Corporate Bank",
        "profile_name": "Signed Amount (+/-) International",
        "description": "Format internasional dengan pemisah desimal titik dan nominal negatif untuk Debit.",
        "date_format": "MM/DD/YYYY",
        "amount_format": "intl",
        "debit_credit_rules": {"mode": "signed_amount", "negative_is": "DB", "positive_is": "CR"},
        "sheet_name": "",
        "is_default": False,
        "is_active": True,
        "headers": [
            {"source_name": "Transaction Date", "target_name": "Posting Date", "required": True, "enabled": True, "aliases": ["Posting Date", "Post Date", "Date"]},
            {"source_name": "Value Date", "target_name": "Effective Date", "required": False, "enabled": True, "aliases": ["Effective Date", "Val Date"]},
            {"source_name": "Branch", "target_name": "Branch", "required": False, "enabled": True, "aliases": ["Branch Code"]},
            {"source_name": "Reference", "target_name": "Journal", "required": False, "enabled": True, "aliases": ["Journal", "Journal ID", "Trx Code"]},
            {"source_name": "Description", "target_name": "Transaction Description", "required": True, "enabled": True, "aliases": ["Details", "Memo", "Narrative", "Transaction Description"]},
            {"source_name": "Amount", "target_name": "Amount", "required": True, "enabled": True, "aliases": ["Net Amount", "Transaction Amount", "Value"]},
            {"source_name": "Balance", "target_name": "Balance", "required": False, "enabled": True, "aliases": ["Running Balance", "Closing Balance"]},
        ],
    },
]


def run_migrations(db_manager, seed_defaults: bool = True):
    from database.db import AppSetting, BankProfile, SchemaMigration

    session = db_manager.session
    try:
        applied = {m.version for m in session.query(SchemaMigration).all()}

        # Migration 001: Seed settings
        if "001_initial_seed" not in applied:
            for key, value, desc in DEFAULT_SETTINGS:
                existing = session.query(AppSetting).filter_by(setting_key=key).first()
                if not existing:
                    session.add(AppSetting(setting_key=key, setting_value=value, description=desc))

            session.add(
                SchemaMigration(
                    version="001_initial_seed",
                    description="Initial application settings",
                )
            )
            session.commit()

        # Migration 001b: Seed baseline bank format profiles when seed_defaults=True
        if seed_defaults and "001_default_profiles" not in applied:
            if session.query(BankProfile).count() == 0:
                for p in DEFAULT_PROFILES:
                    header_cfg = {
                        "headers": p["headers"],
                        "header_detection": {
                            "mode": "automatic",
                            "allow_repeated_headers": True,
                            "case_sensitive": False,
                            "trim_whitespace": True,
                        },
                    }
                    session.add(
                        BankProfile(
                            bank_name=p["bank_name"],
                            profile_name=p["profile_name"],
                            description=p["description"],
                            header_mapping=json.dumps(header_cfg),
                            date_format=p["date_format"],
                            amount_format=p["amount_format"],
                            debit_credit_rules=json.dumps(p["debit_credit_rules"]),
                            sheet_name=p["sheet_name"],
                            profile_signature=compute_profile_signature(p["headers"]),
                            is_default=p["is_default"],
                            is_active=p["is_active"],
                        )
                    )
            session.add(
                SchemaMigration(
                    version="001_default_profiles",
                    description="Baseline bank format profiles",
                )
            )
            session.commit()

        # Migration 002: Ensure legacy bank_profiles with header_row migrate cleanly
        if "002_legacy_header_row_compat" not in applied:
            inspector = inspect(db_manager.engine)
            cols = [c["name"] for c in inspector.get_columns("bank_profiles")]
            if "header_row" in cols:
                # Ensure all existing profiles have automatic detection enabled
                profiles = session.query(BankProfile).all()
                for prof in profiles:
                    cfg = prof.get_header_config()
                    cfg.setdefault("header_detection", {})
                    cfg["header_detection"]["mode"] = "automatic"
                    cfg["header_detection"].setdefault("allow_repeated_headers", True)
                    prof.header_mapping = json.dumps(cfg)
            session.add(
                SchemaMigration(
                    version="002_legacy_header_row_compat",
                    description="Ensure existing bank profiles operate without header_row requirement",
                )
            )
            session.commit()

        # Migration 003: Ensure Indonesian 'K' (Kredit) token is present in existing DB/CR profiles
        if "003_add_k_credit_token" not in applied:
            for prof in session.query(BankProfile).all():
                rules = prof.get_debit_credit_rules()
                if "credit_tokens" in rules and isinstance(rules["credit_tokens"], list):
                    changed = False
                    for tok in ("K", "KR"):
                        if tok not in rules["credit_tokens"]:
                            rules["credit_tokens"].append(tok)
                            changed = True
                    if changed:
                        prof.debit_credit_rules = json.dumps(rules)
            session.add(
                SchemaMigration(
                    version="003_add_k_credit_token",
                    description="Add Indonesian K/KR credit tokens to existing bank profiles",
                )
            )
            session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        db_manager.remove_session()
