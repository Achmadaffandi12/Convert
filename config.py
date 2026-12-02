import os
import secrets

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATA_DIR = os.path.abspath(os.environ.get("DATA_DIR") or BASE_DIR)


def _get_or_create_secret_key() -> str:
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    key_path = os.path.join(DATA_DIR, "logs", ".secret_key")
    os.makedirs(os.path.dirname(key_path), exist_ok=True)
    if os.path.exists(key_path):
        try:
            with open(key_path, "r", encoding="utf-8") as fh:
                existing = fh.read().strip()
                if existing:
                    return existing
        except OSError:
            pass
    generated = secrets.token_hex(32)
    try:
        with open(key_path, "w", encoding="utf-8") as fh:
            fh.write(generated)
    except OSError:
        pass
    return generated


MASTER_TEMPLATE_HEADERS = [
    "Posting Date",
    "Effective Date",
    "Branch",
    "",
    "Journal",
    "Transaction Description",
    "Amount",
    "DB/CR",
    "Balance",
]

TARGET_FIELDS = [
    {"key": "posting_date", "label": "Posting Date", "default_required": True, "description": "Tanggal posting transaksi"},
    {"key": "effective_date", "label": "Effective Date", "default_required": False, "description": "Tanggal efektif / valuta"},
    {"key": "branch", "label": "Branch", "default_required": False, "description": "Kode cabang bank"},
    {"key": "journal", "label": "Journal", "default_required": False, "description": "Kode jurnal / referensi"},
    {"key": "description", "label": "Transaction Description", "default_required": True, "description": "Keterangan atau detail transaksi"},
    {"key": "amount", "label": "Amount", "default_required": True, "description": "Nominal transaksi (tunggal)"},
    {"key": "debit_amount", "label": "Debit Amount", "default_required": False, "description": "Kolom nominal debit terpisah"},
    {"key": "credit_amount", "label": "Credit Amount", "default_required": False, "description": "Kolom nominal kredit terpisah"},
    {"key": "db_cr", "label": "DB/CR", "default_required": False, "description": "Penanda Debit / Credit"},
    {"key": "balance", "label": "Balance", "default_required": False, "description": "Saldo akhir transaksi"},
]


def _normalize_db_url(raw_url: str | None) -> str:
    if not raw_url:
        return f"sqlite:///{os.path.join(DATA_DIR, 'database', 'bank_converter.db').replace(os.sep, '/')}"
    if raw_url.startswith("postgres://"):
        return raw_url.replace("postgres://", "postgresql://", 1)
    return raw_url


class Config:
    SECRET_KEY = _get_or_create_secret_key()
    SQLALCHEMY_DATABASE_URI = _normalize_db_url(os.environ.get("DATABASE_URL"))
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    UPLOAD_FOLDER = os.path.join(DATA_DIR, "uploads")
    EXPORT_FOLDER = os.path.join(DATA_DIR, "exports")
    LOG_FOLDER = os.path.join(DATA_DIR, "logs")
    SAMPLE_FOLDER = os.path.join(BASE_DIR, "samples")
    MAX_CONTENT_LENGTH = 50 * 1024 * 1024  # 50 MB default
    ALLOWED_EXTENSIONS = {"xlsx", "xls", "csv"}
    WTF_CSRF_ENABLED = True
    WTF_CSRF_TIME_LIMIT = 3600 * 8


class TestConfig(Config):
    TESTING = True
    WTF_CSRF_ENABLED = False
