-- Bank Statement Converter Database Schema (SQLite & MySQL-compatible design)
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS schema_migrations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    version VARCHAR(64) NOT NULL UNIQUE,
    description TEXT,
    applied_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS bank_profiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bank_name VARCHAR(120) NOT NULL,
    profile_name VARCHAR(120) NOT NULL,
    description TEXT DEFAULT '',
    header_mapping TEXT NOT NULL, -- JSON structured configuration
    date_format VARCHAR(32) NOT NULL DEFAULT 'auto',
    amount_format VARCHAR(32) NOT NULL DEFAULT 'auto',
    debit_credit_rules TEXT NOT NULL DEFAULT '{}', -- JSON rules
    sheet_name VARCHAR(120) DEFAULT '',
    profile_signature VARCHAR(128) DEFAULT '',
    is_default BOOLEAN NOT NULL DEFAULT 0,
    is_active BOOLEAN NOT NULL DEFAULT 1,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS conversion_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_uuid VARCHAR(64) NOT NULL,
    source_filename VARCHAR(255) NOT NULL,
    stored_filepath VARCHAR(500) NOT NULL,
    bank_name VARCHAR(120) NOT NULL DEFAULT 'Unknown',
    profile_id INTEGER NULL,
    profile_name VARCHAR(120) DEFAULT 'Manual / Auto',
    conversion_date DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    worksheets_processed INTEGER NOT NULL DEFAULT 0,
    selected_worksheets TEXT NOT NULL DEFAULT '[]', -- JSON list
    total_transactions INTEGER NOT NULL DEFAULT 0,
    valid_count INTEGER NOT NULL DEFAULT 0,
    warning_count INTEGER NOT NULL DEFAULT 0,
    error_count INTEGER NOT NULL DEFAULT 0,
    debit_count INTEGER NOT NULL DEFAULT 0,
    credit_count INTEGER NOT NULL DEFAULT 0,
    total_debit_amount NUMERIC(18, 2) NOT NULL DEFAULT 0,
    total_credit_amount NUMERIC(18, 2) NOT NULL DEFAULT 0,
    headers_found INTEGER NOT NULL DEFAULT 0,
    status VARCHAR(32) NOT NULL DEFAULT 'Pending', -- Pending, Completed, Review Required, Failed
    export_filename VARCHAR(255) DEFAULT '',
    export_filepath VARCHAR(500) DEFAULT '',
    date_format_used VARCHAR(32) DEFAULT 'auto',
    amount_format_used VARCHAR(32) DEFAULT 'auto',
    FOREIGN KEY (profile_id) REFERENCES bank_profiles(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS conversion_details (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversion_id INTEGER NOT NULL,
    worksheet_name VARCHAR(120) NOT NULL,
    scanned_rows INTEGER NOT NULL DEFAULT 0,
    headers_found INTEGER NOT NULL DEFAULT 0,
    transaction_segments INTEGER NOT NULL DEFAULT 0,
    transactions_read INTEGER NOT NULL DEFAULT 0,
    blank_rows INTEGER NOT NULL DEFAULT 0,
    non_transaction_rows INTEGER NOT NULL DEFAULT 0,
    review_rows INTEGER NOT NULL DEFAULT 0,
    unrecognized_rows INTEGER NOT NULL DEFAULT 0,
    header_details_json TEXT NOT NULL DEFAULT '[]', -- list of {header_no, excel_row, matched_headers, status, mapping}
    unmapped_columns_json TEXT NOT NULL DEFAULT '[]',
    detection_notes TEXT DEFAULT '',
    FOREIGN KEY (conversion_id) REFERENCES conversion_history(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS conversion_rows (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversion_id INTEGER NOT NULL,
    row_order INTEGER NOT NULL,
    posting_date VARCHAR(20) DEFAULT '',
    effective_date VARCHAR(20) DEFAULT '',
    branch VARCHAR(64) DEFAULT '',
    empty_col VARCHAR(1) DEFAULT '',
    journal VARCHAR(64) DEFAULT '',
    transaction_description TEXT DEFAULT '',
    amount NUMERIC(18, 2) NULL,
    db_cr VARCHAR(8) DEFAULT '',
    balance NUMERIC(18, 2) NULL,
    validation_status VARCHAR(24) NOT NULL DEFAULT 'Valid', -- Valid, Warning, Error, Excluded
    validation_messages TEXT DEFAULT '[]', -- JSON list
    row_classification VARCHAR(40) NOT NULL DEFAULT 'Confirmed Transaction',
    raw_row_json TEXT NOT NULL DEFAULT '{}',
    is_included BOOLEAN NOT NULL DEFAULT 1,
    FOREIGN KEY (conversion_id) REFERENCES conversion_history(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS transaction_audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversion_id INTEGER NOT NULL,
    conversion_row_id INTEGER NULL,
    source_file VARCHAR(255) NOT NULL,
    source_sheet VARCHAR(120) NOT NULL,
    source_row INTEGER NOT NULL,
    detected_header_row INTEGER NULL,
    source_segment INTEGER NOT NULL DEFAULT 0,
    source_column_mapping TEXT NOT NULL DEFAULT '{}',
    processing_status VARCHAR(40) NOT NULL DEFAULT 'Confirmed Transaction',
    status_reason TEXT DEFAULT '',
    raw_values_json TEXT NOT NULL DEFAULT '{}',
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (conversion_id) REFERENCES conversion_history(id) ON DELETE CASCADE,
    FOREIGN KEY (conversion_row_id) REFERENCES conversion_rows(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS app_settings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    setting_key VARCHAR(100) NOT NULL UNIQUE,
    setting_value TEXT NOT NULL DEFAULT '',
    description TEXT DEFAULT '',
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);
