import re
from .data_cleaner import clean_text, parse_amount, parse_and_standardize_date
from .file_reader import RowData


_NON_TRX_PREFIXES = re.compile(
    r"^(account\s*(number|no|name|holder|summary|statement|info(?:rmation)?)|"
    r"nomor\s*rekening|no\.?\s*rek|nama\s*rekening|periode\s*(laporan|mutasi)|"
    r"statement\s*(period|date|of\s*account)|page\s*\d+|halaman\s*\d+|"
    r"bank\s*statement|laporan\s*mutasi|saldo\s*awal|beginning\s*balance|"
    r"ending\s*balance|closing\s*balance|total\s*(debit|credit|mutasi|transaksi)|"
    r"grand\s*total|dicetak\s*(pada|oleh)|printed\s*(on|by)|currency|mata\s*uang)\b",
    re.IGNORECASE,
)


def extract_description_continuation(row: RowData, segment: dict) -> str | None:
    """
    Detect a Crystal Reports / multi-line wrapped description continuation row:
    - Contains ONLY a single non-empty cell mapped exclusively to Transaction Description
    - That cell starts within the Transaction Description header column span (not a full-width page banner)
    - Has no date, no amount, no DB/CR, no branch/journal/balance
    - Is not a report header/footer metadata label
    """
    if row.is_blank or len(row.non_empty_cells()) != 1:
        return None
    resolved = row.resolve_segment_cells(segment["column_mapping"])
    if set(resolved.keys()) != {"Transaction Description"}:
        return None
    desc_cell = resolved["Transaction Description"]
    desc_cols = segment["target_to_cols"].get("Transaction Description", [])
    if desc_cols:
        hdr_info = segment["column_mapping"].get(desc_cols[0], {})
        h_start = hdr_info.get("col_start") or desc_cols[0]
        h_end = hdr_info.get("col_end") or desc_cols[0]
        if not (h_start <= desc_cell.col <= h_end):
            return None
    text = clean_text(desc_cell.display_value)
    if not text or _NON_TRX_PREFIXES.search(text):
        return None
    return text


def classify_segment_row(
    row: RowData,
    segment: dict,
    date_format: str = "auto",
    amount_format: str = "auto",
    ignored_source_rows: set[int] | None = None,
    included_source_rows: set[int] | None = None,
    in_non_transaction_section: bool = False,
) -> dict:
    """
    Classify a row inside a table segment into:
    - Confirmed Transaction
    - Confirmed Non-Transaction
    - Potential Transaction
    - Unrecognized Row
    Returns classification, extracted raw target fields, and explanation reason.
    """
    ignored_rows = ignored_source_rows or set()
    included_rows = included_source_rows or set()

    if row.row_number in ignored_rows:
        return {
            "classification": "Confirmed Non-Transaction",
            "reason": "Diabaikan secara manual oleh pengguna.",
            "include_in_output": False,
            "fields": {},
        }

    if row.is_blank:
        return {
            "classification": "Confirmed Non-Transaction",
            "reason": "Baris kosong.",
            "include_in_output": False,
            "fields": {},
        }

    col_mapping = segment["column_mapping"]
    resolved_targets = row.resolve_segment_cells(col_mapping)

    posting_cell = resolved_targets.get("Posting Date")
    effective_cell = resolved_targets.get("Effective Date")
    branch_cell = resolved_targets.get("Branch")
    journal_cell = resolved_targets.get("Journal")
    desc_cell = resolved_targets.get("Transaction Description")
    amt_cell = resolved_targets.get("Amount")
    debit_cell = resolved_targets.get("Debit Amount")
    credit_cell = resolved_targets.get("Credit Amount")
    db_cr_cell = resolved_targets.get("DB/CR")
    bal_cell = resolved_targets.get("Balance")

    fields = {
        "posting_date_raw": posting_cell.value if posting_cell else None,
        "effective_date_raw": effective_cell.value if effective_cell else None,
        "branch_raw": branch_cell.display_value if branch_cell else "",
        "journal_raw": journal_cell.display_value if journal_cell else "",
        "description_raw": desc_cell.display_value if desc_cell else "",
        "amount_raw": amt_cell.value if amt_cell else None,
        "debit_raw": debit_cell.value if debit_cell else None,
        "credit_raw": credit_cell.value if credit_cell else None,
        "db_cr_raw": db_cr_cell.display_value if db_cr_cell else "",
        "balance_raw": bal_cell.value if bal_cell else None,
    }

    has_date = posting_cell is not None
    date_parsed = parse_and_standardize_date(fields["posting_date_raw"], date_format=date_format) if has_date else None
    has_valid_or_ambiguous_date = bool(date_parsed and (date_parsed["valid"] or date_parsed["ambiguous"]))

    has_amt_cell = (amt_cell is not None) or (debit_cell is not None) or (credit_cell is not None)
    amt_parsed = parse_amount(fields["amount_raw"], amount_format=amount_format) if amt_cell else None
    deb_parsed = parse_amount(fields["debit_raw"], amount_format=amount_format) if debit_cell else None
    crd_parsed = parse_amount(fields["credit_raw"], amount_format=amount_format) if credit_cell else None

    has_numeric_amount = any(
        p and p.get("valid") and p.get("value") is not None
        for p in (amt_parsed, deb_parsed, crd_parsed)
    )

    has_desc = bool(clean_text(fields["description_raw"]))

    # IMPORTANT: Never drop a row just because description has words like "Account" or "Statement"
    # if it aligns with date + amount in the transaction columns!
    if row.row_number in included_rows:
        return {
            "classification": "Confirmed Transaction",
            "reason": "Dikonfirmasi manual oleh pengguna.",
            "include_in_output": True,
            "fields": fields,
        }

    if has_valid_or_ambiguous_date and has_numeric_amount:
        return {
            "classification": "Confirmed Transaction",
            "reason": "Memiliki tanggal dan nominal transaksi valid.",
            "include_in_output": True,
            "fields": fields,
        }

    # Check if all non-empty cells in the row are outside the mapped columns, or purely report metadata
    non_empty = row.non_empty_cells()
    row_text_joined = " ".join(c.display_value for c in non_empty)
    mapped_col_indices = set(segment["column_mapping"].keys())
    aligned_count = sum(1 for c in non_empty if c.col in mapped_col_indices)

    if not has_valid_or_ambiguous_date and not has_numeric_amount:
        # Does it match known report header/footer/account metadata?
        if in_non_transaction_section or _NON_TRX_PREFIXES.search(row_text_joined) or aligned_count <= 1:
            return {
                "classification": "Confirmed Non-Transaction",
                "reason": "Baris informasi laporan/rekening tanpa tanggal dan nominal transaksi.",
                "include_in_output": False,
                "fields": fields,
            }
        # Has description text inside the description column only (could be continuation or note)
        if has_desc and not has_amt_cell and not has_date:
            return {
                "classification": "Potential Transaction",
                "reason": "Baris hanya berisi teks di kolom deskripsi tanpa tanggal atau nominal (perlu pemeriksaan).",
                "include_in_output": True,
                "fields": fields,
            }
        return {
            "classification": "Confirmed Non-Transaction",
            "reason": "Baris nontransaksi (tidak memiliki tanggal maupun nominal).",
            "include_in_output": False,
            "fields": fields,
        }

    # Has date OR has amount, or unparsed date/amount -> do NOT silently drop!
    if not has_valid_or_ambiguous_date and has_numeric_amount:
        # Could be a summary row like "Total Debit | 5,000,000" if description starts with Total/Ending Balance
        if _NON_TRX_PREFIXES.search(row_text_joined) and not has_date:
            return {
                "classification": "Confirmed Non-Transaction",
                "reason": "Baris ringkasan/saldo laporan tanpa tanggal transaksi.",
                "include_in_output": False,
                "fields": fields,
            }
        return {
            "classification": "Potential Transaction",
            "reason": "Memiliki nominal tetapi tanggal transaksi tidak ada atau tidak valid.",
            "include_in_output": True,
            "fields": fields,
        }

    if has_valid_or_ambiguous_date and not has_numeric_amount:
        return {
            "classification": "Potential Transaction",
            "reason": "Memiliki tanggal tetapi nominal transaksi kosong atau tidak terbaca.",
            "include_in_output": True,
            "fields": fields,
        }

    return {
        "classification": "Unrecognized Row",
        "reason": "Struktur baris tidak sesuai pola transaksi segmen.",
        "include_in_output": True,
        "fields": fields,
    }
