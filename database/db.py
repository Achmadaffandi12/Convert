import json
import os
from datetime import datetime, timezone
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    create_engine,
    event,
    inspect,
    text,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import declarative_base, relationship, scoped_session, sessionmaker

Base = declarative_base()


@event.listens_for(Engine, "connect")
def _set_sqlite_pragma(dbapi_connection, connection_record):
    # Enable foreign keys when running on SQLite
    module_name = type(dbapi_connection).__module__
    if "sqlite3" in module_name:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


def _utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class SchemaMigration(Base):
    __tablename__ = "schema_migrations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    version = Column(String(64), nullable=False, unique=True)
    description = Column(Text, default="")
    applied_at = Column(DateTime, nullable=False, default=_utcnow)


class BankProfile(Base):
    __tablename__ = "bank_profiles"

    id = Column(Integer, primary_key=True, autoincrement=True)
    bank_name = Column(String(120), nullable=False)
    profile_name = Column(String(120), nullable=False)
    description = Column(Text, default="")
    header_mapping = Column(Text, nullable=False)
    date_format = Column(String(32), nullable=False, default="auto")
    amount_format = Column(String(32), nullable=False, default="auto")
    debit_credit_rules = Column(Text, nullable=False, default="{}")
    sheet_name = Column(String(120), default="")
    profile_signature = Column(String(128), default="")
    is_default = Column(Boolean, nullable=False, default=False)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, nullable=False, default=_utcnow)
    updated_at = Column(DateTime, nullable=False, default=_utcnow, onupdate=_utcnow)

    conversions = relationship("ConversionHistory", back_populates="profile")

    def get_header_config(self) -> dict:
        try:
            data = json.loads(self.header_mapping or "{}")
            if isinstance(data, dict):
                return data
        except (ValueError, TypeError):
            pass
        return {"headers": [], "header_detection": {"mode": "automatic", "allow_repeated_headers": True}}

    def get_debit_credit_rules(self) -> dict:
        try:
            data = json.loads(self.debit_credit_rules or "{}")
            if isinstance(data, dict):
                return data
        except (ValueError, TypeError):
            pass
        return {}

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "bank_name": self.bank_name,
            "profile_name": self.profile_name,
            "description": self.description or "",
            "header_mapping": self.get_header_config(),
            "date_format": self.date_format,
            "amount_format": self.amount_format,
            "debit_credit_rules": self.get_debit_credit_rules(),
            "sheet_name": self.sheet_name or "",
            "profile_signature": self.profile_signature or "",
            "is_default": bool(self.is_default),
            "is_active": bool(self.is_active),
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class ConversionHistory(Base):
    __tablename__ = "conversion_history"

    id = Column(Integer, primary_key=True, autoincrement=True)
    batch_uuid = Column(String(64), nullable=False)
    source_filename = Column(String(255), nullable=False)
    stored_filepath = Column(String(500), nullable=False)
    bank_name = Column(String(120), nullable=False, default="Unknown")
    profile_id = Column(Integer, ForeignKey("bank_profiles.id", ondelete="SET NULL"), nullable=True)
    profile_name = Column(String(120), default="Auto / Manual")
    conversion_date = Column(DateTime, nullable=False, default=_utcnow)
    worksheets_processed = Column(Integer, nullable=False, default=0)
    selected_worksheets = Column(Text, nullable=False, default="[]")
    total_transactions = Column(Integer, nullable=False, default=0)
    valid_count = Column(Integer, nullable=False, default=0)
    warning_count = Column(Integer, nullable=False, default=0)
    error_count = Column(Integer, nullable=False, default=0)
    debit_count = Column(Integer, nullable=False, default=0)
    credit_count = Column(Integer, nullable=False, default=0)
    total_debit_amount = Column(Numeric(18, 2), nullable=False, default=0)
    total_credit_amount = Column(Numeric(18, 2), nullable=False, default=0)
    headers_found = Column(Integer, nullable=False, default=0)
    status = Column(String(32), nullable=False, default="Pending")
    export_filename = Column(String(255), default="")
    export_filepath = Column(String(500), default="")
    date_format_used = Column(String(32), default="auto")
    amount_format_used = Column(String(32), default="auto")

    profile = relationship("BankProfile", back_populates="conversions")
    details = relationship(
        "ConversionDetail",
        back_populates="conversion",
        cascade="all, delete-orphan",
    )
    rows = relationship(
        "ConversionRow",
        back_populates="conversion",
        cascade="all, delete-orphan",
        order_by="ConversionRow.row_order",
    )
    audits = relationship(
        "TransactionAudit",
        back_populates="conversion",
        cascade="all, delete-orphan",
    )


class ConversionDetail(Base):
    __tablename__ = "conversion_details"

    id = Column(Integer, primary_key=True, autoincrement=True)
    conversion_id = Column(Integer, ForeignKey("conversion_history.id", ondelete="CASCADE"), nullable=False)
    worksheet_name = Column(String(120), nullable=False)
    scanned_rows = Column(Integer, nullable=False, default=0)
    headers_found = Column(Integer, nullable=False, default=0)
    transaction_segments = Column(Integer, nullable=False, default=0)
    transactions_read = Column(Integer, nullable=False, default=0)
    blank_rows = Column(Integer, nullable=False, default=0)
    non_transaction_rows = Column(Integer, nullable=False, default=0)
    review_rows = Column(Integer, nullable=False, default=0)
    unrecognized_rows = Column(Integer, nullable=False, default=0)
    header_details_json = Column(Text, nullable=False, default="[]")
    unmapped_columns_json = Column(Text, nullable=False, default="[]")
    detection_notes = Column(Text, default="")

    conversion = relationship("ConversionHistory", back_populates="details")

    def get_header_details(self) -> list:
        try:
            return json.loads(self.header_details_json or "[]")
        except (ValueError, TypeError):
            return []

    def get_unmapped_columns(self) -> list:
        try:
            return json.loads(self.unmapped_columns_json or "[]")
        except (ValueError, TypeError):
            return []


class ConversionRow(Base):
    __tablename__ = "conversion_rows"

    id = Column(Integer, primary_key=True, autoincrement=True)
    conversion_id = Column(Integer, ForeignKey("conversion_history.id", ondelete="CASCADE"), nullable=False)
    row_order = Column(Integer, nullable=False)
    posting_date = Column(String(20), default="")
    effective_date = Column(String(20), default="")
    branch = Column(String(64), default="")
    empty_col = Column(String(1), default="")
    journal = Column(String(64), default="")
    transaction_description = Column(Text, default="")
    amount = Column(Numeric(18, 2), nullable=True)
    db_cr = Column(String(8), default="")
    balance = Column(Numeric(18, 2), nullable=True)
    validation_status = Column(String(24), nullable=False, default="Valid")
    validation_messages = Column(Text, default="[]")
    row_classification = Column(String(40), nullable=False, default="Confirmed Transaction")
    raw_row_json = Column(Text, nullable=False, default="{}")
    is_included = Column(Boolean, nullable=False, default=True)

    conversion = relationship("ConversionHistory", back_populates="rows")
    audit = relationship(
        "TransactionAudit",
        back_populates="conversion_row",
        uselist=False,
        cascade="all, delete-orphan",
    )

    def get_validation_messages(self) -> list:
        try:
            return json.loads(self.validation_messages or "[]")
        except (ValueError, TypeError):
            return []


class TransactionAudit(Base):
    __tablename__ = "transaction_audit"

    id = Column(Integer, primary_key=True, autoincrement=True)
    conversion_id = Column(Integer, ForeignKey("conversion_history.id", ondelete="CASCADE"), nullable=False)
    conversion_row_id = Column(Integer, ForeignKey("conversion_rows.id", ondelete="CASCADE"), nullable=True)
    source_file = Column(String(255), nullable=False)
    source_sheet = Column(String(120), nullable=False)
    source_row = Column(Integer, nullable=False)
    detected_header_row = Column(Integer, nullable=True)
    source_segment = Column(Integer, nullable=False, default=0)
    source_column_mapping = Column(Text, nullable=False, default="{}")
    processing_status = Column(String(40), nullable=False, default="Confirmed Transaction")
    status_reason = Column(Text, default="")
    raw_values_json = Column(Text, nullable=False, default="{}")
    created_at = Column(DateTime, nullable=False, default=_utcnow)

    conversion = relationship("ConversionHistory", back_populates="audits")
    conversion_row = relationship("ConversionRow", back_populates="audit")


class AppSetting(Base):
    __tablename__ = "app_settings"

    id = Column(Integer, primary_key=True, autoincrement=True)
    setting_key = Column(String(100), nullable=False, unique=True)
    setting_value = Column(Text, nullable=False, default="")
    description = Column(Text, default="")
    updated_at = Column(DateTime, nullable=False, default=_utcnow, onupdate=_utcnow)


class DatabaseManager:
    def __init__(self):
        self.engine = None
        self.session_factory = None
        self.Session = None

    def configure(self, database_uri: str):
        if database_uri.startswith("sqlite:///"):
            db_path = database_uri.replace("sqlite:///", "", 1)
            db_dir = os.path.dirname(db_path)
            if db_dir:
                os.makedirs(db_dir, exist_ok=True)
        connect_args = {"check_same_thread": False} if database_uri.startswith("sqlite") else {}
        self.engine = create_engine(database_uri, connect_args=connect_args, future=True)
        self.session_factory = sessionmaker(bind=self.engine, autoflush=False, expire_on_commit=False)
        self.Session = scoped_session(self.session_factory)

    @property
    def session(self):
        return self.Session()

    def remove_session(self):
        if self.Session is not None:
            self.Session.remove()


db = DatabaseManager()


def init_db(database_uri: str, seed_defaults: bool = True):
    db.configure(database_uri)
    Base.metadata.create_all(db.engine)
    from .migrations.runner import run_migrations
    run_migrations(db, seed_defaults=seed_defaults)
    return db
