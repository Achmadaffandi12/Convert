import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any


_MONTH_MAP = {
    "jan": 1, "januari": 1, "january": 1,
    "feb": 2, "februari": 2, "february": 2,
    "mar": 3, "maret": 3, "march": 3,
    "apr": 4, "april": 4,
    "mei": 5, "may": 5,
    "jun": 6, "juni": 6, "june": 6,
    "jul": 7, "juli": 7, "july": 7,
    "agu": 8, "agt": 8, "agustus": 8, "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "okt": 10, "oktober": 10, "oct": 10, "october": 10,
    "nov": 11, "nop": 11, "november": 11,
    "des": 12, "desember": 12, "dec": 12, "december": 12,
}

_SLASH_OR_DASH_NUM_RE = re.compile(r"^(\d{1,2})[-/\.](\d{1,2})[-/\.](\d{2,4})(?:\s+\d{1,2}:\d{2}(?::\d{2})?)?$")
_ISO_DATE_RE = re.compile(r"^(\d{4})[-/\.](\d{1,2})[-/\.](\d{1,2})(?:[T\s]\d{1,2}:\d{2}(?::\d{2})?)?$")
_TEXT_MONTH_RE = re.compile(r"^(\d{1,2})[-\s\.]([A-Za-z]+)[-\s\.,]+(\d{2,4})$")
_DATE_TRAILING_NUM_RE = re.compile(r"^(.*?\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4})\s+(\d{6,12})\b(.*)$")
_ZERO_PREFIX_MID_RE = re.compile(r"^(0{10,})\s+(\d{6,12})\s+(\d{6})\b(.*)$")
_QRIS_SEGMENT_RE = re.compile(
    r"^(QRISPAYMENT\S*(?:\s+BAT\d+)?(?:\s+QR)?)\s+((?:KFA|KF)\b.*?)(?:\s+(\d{8}))?$",
    re.IGNORECASE,
)
_OUTLET_SEGMENT_RE = re.compile(r"^(KFA|KF)(?:\b|\s|$)", re.IGNORECASE)
_TRX_COUNT_RE = re.compile(r"^\d+\s+TRX$", re.IGNORECASE)
_PEMINDAHAN_NAME_RE = re.compile(r"^(PEMINDAHAN\s+(?:DARI|KE)\s+\d+)\s+(.+)$", re.IGNORECASE)

KNOWN_MIDS = {
    "209904517", "209176080", "209176023", "209176031", "209176098", "209175892",
    "209904518", "209176072", "209175900", "209176056", "209176106", "209176189",
    "209904519", "209176130", "209904521", "209904522", "209904523", "209904524",
    "209176122", "209904525", "209904526", "209904527", "209176114", "209176205",
    "209904528", "209904529", "209904520",
}
_KNOWN_MID_RE = re.compile(r"\b(" + "|".join(sorted(KNOWN_MIDS)) + r")\b")


def clean_text(value: Any) -> str:
    """Trim excessive whitespace/tabs/newlines while preserving original transaction text."""
    if value is None:
        return ""
    s = str(value)
    s = s.replace("\xa0", " ").replace("\t", " ").replace("\r", " ").replace("\n", " ")
    s = re.sub(r"\s+", " ", s).strip()
    return s


def split_description_parts(text: str | None, delimiter: str = "|") -> list[str]:
    """Split a transaction description by delimiter and trim whitespace per segment."""
    if not text:
        return []
    delim = delimiter or "|"
    return [clean_text(part) for part in str(text).split(delim)]


def get_max_description_splits(rows: list, delimiter: str = "|") -> int:
    """
    Return the maximum number of segments across rows if at least one row
    contains the delimiter; otherwise return 0 (no splitting needed).
    """
    delim = delimiter or "|"
    has_delim = False
    max_parts = 0
    for row in rows:
        desc = getattr(row, "transaction_description", None)
        if not desc:
            continue
        if delim in desc:
            has_delim = True
            parts = split_description_parts(desc, delim)
            if len(parts) > max_parts:
                max_parts = len(parts)
    return max_parts if has_delim else 0


def extract_mid_from_segment(text: str) -> tuple[str, str]:
    """
    Extract MID code from a description segment, supporting:
    1. '<text> <DD/MM/YY(YY)> <MID>' (e.g. 'OTOPAY KD 01/11/26 209176130')
    2. '0000000000000000 <MID> <DDMMYY>' (e.g. '0000000000000000 209175900 261126')
    3. Any explicitly listed KNOWN_MIDS token inside the segment.
    Returns (cleaned_segment_without_mid, extracted_mid).
    """
    if not text:
        return "", ""
    s = text.strip()

    # 1. Zero-prefixed QRIS segment: 0000000000000000 <MID> <DDMMYY>
    m_zero = _ZERO_PREFIX_MID_RE.match(s)
    if m_zero:
        mid = m_zero.group(2).strip()
        rest = f"{m_zero.group(1)} {m_zero.group(3)} {m_zero.group(4)}".strip()
        return re.sub(r"\s+", " ", rest), mid

    # 2. Date followed by trailing MID number: OTOPAY KD 01/11/26 209176130
    m_date = _DATE_TRAILING_NUM_RE.match(s)
    if m_date:
        mid = m_date.group(2).strip()
        rest = f"{m_date.group(1)} {m_date.group(3)}".strip()
        return re.sub(r"\s+", " ", rest), mid

    # 3. Fallback: explicit known MID list
    m_known = _KNOWN_MID_RE.search(s)
    if m_known:
        mid = m_known.group(1)
        rest = (s[:m_known.start()] + " " + s[m_known.end():]).strip()
        return re.sub(r"\s+", " ", rest), mid

    return s, ""


def _is_semantic_bank_statement(rows: list, delimiter: str = "|") -> bool:
    """Detect whether descriptions follow structured bank pipe segments (PEMINDAHAN/OTOPAY/QRIS/Cash Pool/KF)."""
    marker_re = re.compile(r"(PEMINDAHAN\s+(?:DARI|KE)|OTOPAY|QRISPAYMENT|Cash\s+Pool|\bKFA?\s+\d{2,4})", re.IGNORECASE)
    for row in rows[:50]:
        desc = getattr(row, "transaction_description", "") or ""
        if delimiter in desc and marker_re.search(desc):
            return True
    return False


def parse_semantic_bank_description(description: str | None, delimiter: str = "|") -> dict[str, str]:
    """
    Classify pipe-delimited bank description segments by semantic meaning into fixed,
    consistent columns regardless of how many '|' delimiters appear in each row:
    - Trx Type
    - Source / Target
    - Outlet
    - Channel / Info
    - MID
    - Ref / Batch
    """
    parts = split_description_parts(description, delimiter)
    trx_type = ""
    source_target = ""
    outlet = ""
    channel_parts: list[str] = []
    mid = ""
    ref_parts: list[str] = []

    for idx, raw_p in enumerate(parts):
        if not raw_p:
            continue
        p, found_mid = extract_mid_from_segment(raw_p)
        if found_mid and not mid:
            mid = found_mid
        if not p:
            continue

        p_upper = p.upper()
        if idx == 0:
            trx_type = p
        elif p_upper.startswith(("PEMINDAHAN DARI", "PEMINDAHAN KE")):
            m_pem = _PEMINDAHAN_NAME_RE.match(p)
            if m_pem:
                source_target = m_pem.group(1).strip()
                if not outlet:
                    outlet = m_pem.group(2).strip()
            else:
                source_target = p
        elif "IONPAY" in p_upper:
            if not outlet:
                outlet = p
        elif _OUTLET_SEGMENT_RE.match(p):
            outlet = p
        elif "QRISPAYMENT" in p_upper:
            m_qris = _QRIS_SEGMENT_RE.match(p)
            if m_qris:
                channel_parts.append(m_qris.group(1).strip())
                if not outlet and m_qris.group(2):
                    outlet = m_qris.group(2).strip()
                if m_qris.group(3):
                    ref_parts.append(m_qris.group(3).strip())
            else:
                channel_parts.append(p)
        elif p_upper.startswith("OTOPAY") or "CASH POOL" in p_upper or _TRX_COUNT_RE.match(p):
            channel_parts.append(p)
        else:
            ref_parts.append(p)

    return {
        "Trx Type": trx_type,
        "Source / Target": source_target,
        "Outlet": outlet,
        "Channel / Info": " ".join(channel_parts),
        "MID": mid,
        "Ref / Batch": " ".join(ref_parts),
    }


def build_description_split_columns(rows: list, delimiter: str = "|", extract_mid: bool = True) -> tuple[list[str], dict[int, list[str]]]:
    """
    Compute consistent split columns for pipe-delimited descriptions.
    - When structured Indonesian bank segments are detected (PEMINDAHAN/OTOPAY/QRIS/Cash Pool/KF),
      maps each segment by content meaning into fixed semantic columns:
      ['Trx Type', 'Source / Target', 'Outlet', 'Channel / Info', 'MID', 'Ref / Batch'].
    - Otherwise falls back to positional Desc 1..Desc N (+ MID if any MID detected).
    """
    max_parts = get_max_description_splits(rows, delimiter)
    if max_parts <= 1:
        return [], {}

    if _is_semantic_bank_statement(rows, delimiter):
        semantic_order = ["Trx Type", "Source / Target", "Outlet", "Channel / Info", "MID", "Ref / Batch"]
        parsed_sem = {row.id: parse_semantic_bank_description(getattr(row, "transaction_description", ""), delimiter) for row in rows}
        active_headers = [
            col for col in semantic_order
            if any(parsed_sem[r.id][col] for r in rows)
        ]
        row_values = {
            row.id: [parsed_sem[row.id][col] for col in active_headers]
            for row in rows
        }
        return active_headers, row_values

    parsed_rows: dict[int, tuple[list[str], str]] = {}
    any_mid = False

    for row in rows:
        parts = split_description_parts(getattr(row, "transaction_description", ""), delimiter)
        cleaned_parts: list[str] = []
        row_mid = ""
        for part in parts:
            if extract_mid and not row_mid:
                cleaned_p, found_mid = extract_mid_from_segment(part)
                if found_mid:
                    row_mid = found_mid
                    any_mid = True
                cleaned_parts.append(cleaned_p)
            else:
                cleaned_parts.append(part)
        parsed_rows[row.id] = (cleaned_parts, row_mid)

    headers: list[str] = [f"Desc {idx + 1}" for idx in range(max_parts)]
    if any_mid:
        headers.append("MID")

    row_values: dict[int, list[str]] = {}
    for row in rows:
        c_parts, row_mid = parsed_rows.get(row.id, ([], ""))
        expanded = c_parts[:max_parts] + [""] * max(0, max_parts - len(c_parts))
        if any_mid:
            expanded.append(row_mid)
        row_values[row.id] = expanded

    return headers, row_values


def resolve_display_db_cr(row_obj, audit_obj=None, dbcr_fmt: str = "raw") -> str:
    """
    Return DB/CR display value:
    - 'raw': original source token from TransactionAudit if DB/CR column was mapped (e.g. 'D' / 'K'),
             falling back to standardized value when no DB/CR column existed in source.
    - 'standard': Master Template normalized ('DB' or 'CR')
    """
    std_val = getattr(row_obj, "db_cr", "") or ""
    if (dbcr_fmt or "raw").lower() == "standard":
        return std_val

    aud = audit_obj or getattr(row_obj, "audit", None)
    if aud is not None:
        try:
            import json
            col_map = json.loads(aud.source_column_mapping or "{}")
            raw_vals = json.loads(aud.raw_values_json or "{}")
            for col_letter, mapping_desc in col_map.items():
                if str(mapping_desc).endswith("-> DB/CR"):
                    raw_tok = clean_text(raw_vals.get(col_letter, "")).upper()
                    if raw_tok:
                        return raw_tok
        except (ValueError, TypeError):
            pass

    return std_val


def infer_date_format_from_values(raw_values: list[Any]) -> tuple[str, bool]:
    """
    Inspect a collection of raw date values to determine whether slash/dash dates
    are unambiguously DD/MM/YYYY, MM/DD/YYYY, ISO, or ambiguous.
    Returns (inferred_format, is_ambiguous).
    """
    saw_dmy_only = False
    saw_mdy_only = False
    saw_ambiguous_numeric = False

    for val in raw_values:
        if isinstance(val, (datetime, date)):
            continue
        s = clean_text(val)
        if not s:
            continue
        if _ISO_DATE_RE.match(s) or _TEXT_MONTH_RE.match(s):
            continue
        m = _SLASH_OR_DASH_NUM_RE.match(s)
        if m:
            p1, p2 = int(m.group(1)), int(m.group(2))
            if p1 > 12 and p2 <= 12:
                saw_dmy_only = True
            elif p2 > 12 and p1 <= 12:
                saw_mdy_only = True
            elif p1 <= 12 and p2 <= 12 and p1 != p2:
                saw_ambiguous_numeric = True

    if saw_dmy_only and not saw_mdy_only:
        return "DD/MM/YYYY", False
    if saw_mdy_only and not saw_dmy_only:
        return "MM/DD/YYYY", False
    if saw_dmy_only and saw_mdy_only:
        return "ambiguous", True
    if saw_ambiguous_numeric:
        return "ambiguous", True
    return "DD/MM/YYYY", False


def _normalize_year(y: int) -> int:
    if y < 100:
        return 2000 + y if y <= 69 else 1900 + y
    return y


def parse_and_standardize_date(val: Any, date_format: str = "auto") -> dict:
    """
    Parse a date value according to explicit or inferred date_format.
    Returns dict: {
        "formatted": "DD/MM/YYYY" or "",
        "raw": str,
        "valid": bool,
        "ambiguous": bool,
        "error": str
    }
    """
    if val is None:
        return {"formatted": "", "raw": "", "valid": True, "ambiguous": False, "error": ""}

    if isinstance(val, datetime):
        return {
            "formatted": val.strftime("%d/%m/%Y"),
            "raw": val.strftime("%Y-%m-%d %H:%M:%S"),
            "valid": True,
            "ambiguous": False,
            "error": "",
        }
    if isinstance(val, date):
        return {
            "formatted": val.strftime("%d/%m/%Y"),
            "raw": val.strftime("%Y-%m-%d"),
            "valid": True,
            "ambiguous": False,
            "error": "",
        }

    s = clean_text(val)
    if not s:
        return {"formatted": "", "raw": "", "valid": True, "ambiguous": False, "error": ""}

    # 1. ISO format YYYY-MM-DD
    m_iso = _ISO_DATE_RE.match(s)
    if m_iso:
        try:
            dt = datetime(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3)))
            return {"formatted": dt.strftime("%d/%m/%Y"), "raw": s, "valid": True, "ambiguous": False, "error": ""}
        except ValueError:
            return {"formatted": "", "raw": s, "valid": False, "ambiguous": False, "error": f"Tanggal ISO tidak valid: '{s}'"}

    # 2. Text month format e.g. 01 Dec 2026
    m_txt = _TEXT_MONTH_RE.match(s)
    if m_txt:
        day = int(m_txt.group(1))
        mon_str = m_txt.group(2).lower()
        year = _normalize_year(int(m_txt.group(3)))
        mon = _MONTH_MAP.get(mon_str)
        if mon:
            try:
                dt = datetime(year, mon, day)
                return {"formatted": dt.strftime("%d/%m/%Y"), "raw": s, "valid": True, "ambiguous": False, "error": ""}
            except ValueError:
                pass

    # 3. Slash/dash/dot numeric date
    m_num = _SLASH_OR_DASH_NUM_RE.match(s)
    if m_num:
        p1 = int(m_num.group(1))
        p2 = int(m_num.group(2))
        year = _normalize_year(int(m_num.group(3)))

        fmt = (date_format or "auto").upper()
        if fmt in ("MM/DD/YYYY", "MM-DD-YYYY", "MDY"):
            try:
                dt = datetime(year, p1, p2)
                return {"formatted": dt.strftime("%d/%m/%Y"), "raw": s, "valid": True, "ambiguous": False, "error": ""}
            except ValueError:
                return {"formatted": "", "raw": s, "valid": False, "ambiguous": False, "error": f"Tanggal tidak cocok format MM/DD/YYYY: '{s}'"}

        if fmt in ("DD/MM/YYYY", "DD-MM-YYYY", "DD.MM.YYYY", "DMY"):
            try:
                dt = datetime(year, p2, p1)
                return {"formatted": dt.strftime("%d/%m/%Y"), "raw": s, "valid": True, "ambiguous": False, "error": ""}
            except ValueError:
                return {"formatted": "", "raw": s, "valid": False, "ambiguous": False, "error": f"Tanggal tidak cocok format DD/MM/YYYY: '{s}'"}

        # Auto mode: only auto-resolve if unambiguous
        if p1 > 12 >= p2:
            try:
                dt = datetime(year, p2, p1)
                return {"formatted": dt.strftime("%d/%m/%Y"), "raw": s, "valid": True, "ambiguous": False, "error": ""}
            except ValueError:
                pass
        elif p2 > 12 >= p1:
            try:
                dt = datetime(year, p1, p2)
                return {"formatted": dt.strftime("%d/%m/%Y"), "raw": s, "valid": True, "ambiguous": False, "error": ""}
            except ValueError:
                pass
        elif p1 == p2 and 1 <= p1 <= 12:
            try:
                dt = datetime(year, p2, p1)
                return {"formatted": dt.strftime("%d/%m/%Y"), "raw": s, "valid": True, "ambiguous": False, "error": ""}
            except ValueError:
                pass
        elif p1 <= 12 and p2 <= 12:
            # Genuinely ambiguous in auto mode (e.g., 03/04/2026)
            return {
                "formatted": s,
                "raw": s,
                "valid": False,
                "ambiguous": True,
                "error": f"Format tanggal ambigu '{s}' (DD/MM/YYYY atau MM/DD/YYYY). Harap konfirmasi format tanggal.",
            }

    return {"formatted": "", "raw": s, "valid": False, "ambiguous": False, "error": f"Format tanggal tidak dikenali: '{s}'"}


def infer_amount_format_from_values(raw_values: list[Any]) -> str:
    """
    Inspect numeric strings across a column/sheet to distinguish Indonesian (id: 1.000.000,00)
    from International (intl: 1,000,000.00) when amount_format='auto'.
    """
    id_votes = 0
    intl_votes = 0

    for val in raw_values:
        if isinstance(val, (int, float, Decimal)):
            continue
        s = clean_text(val)
        if not s:
            continue
        # Strip currency and parens/sign
        s = re.sub(r"^(rp\.?|idr|usd|\$|eur)\s*", "", s, flags=re.IGNORECASE)
        s = s.strip("()+- ")

        if "." in s and "," in s:
            if s.rfind(",") > s.rfind("."):
                id_votes += 3
            else:
                intl_votes += 3
        elif re.match(r"^\d{1,3}(\.\d{3})+$", s):
            # Multiple dots or single dot with 3 digits like 500.000 or 1.000.000
            if s.count(".") >= 2:
                id_votes += 3
            else:
                id_votes += 1
        elif re.match(r"^\d{1,3}(,\d{3})+$", s):
            if s.count(",") >= 2:
                intl_votes += 3
            else:
                intl_votes += 1
        elif re.match(r"^\d+,\d{1,2}$", s):
            id_votes += 2
        elif re.match(r"^\d+\.\d{1,2}$", s):
            intl_votes += 2

    if id_votes > intl_votes:
        return "id"
    if intl_votes > id_votes:
        return "intl"
    return "intl"


def parse_amount(val: Any, amount_format: str = "auto") -> dict:
    """
    Parse monetary amount into Decimal (preserving sign).
    Returns dict: {
        "value": Decimal | None,
        "abs_value": Decimal | None,
        "is_negative": bool,
        "explicit_positive": bool,
        "raw": str,
        "valid": bool,
        "error": str
    }
    """
    if val is None:
        return {"value": None, "abs_value": None, "is_negative": False, "explicit_positive": False, "raw": "", "valid": True, "error": ""}

    if isinstance(val, bool):
        return {"value": None, "abs_value": None, "is_negative": False, "explicit_positive": False, "raw": str(val), "valid": False, "error": "Nilai nominal tidak valid (boolean)."}

    if isinstance(val, (int, float, Decimal)):
        try:
            d = Decimal(str(val)).quantize(Decimal("0.01"))
            return {
                "value": d,
                "abs_value": abs(d),
                "is_negative": d < 0,
                "explicit_positive": False,
                "raw": str(val),
                "valid": True,
                "error": "",
            }
        except (InvalidOperation, ValueError):
            return {"value": None, "abs_value": None, "is_negative": False, "explicit_positive": False, "raw": str(val), "valid": False, "error": f"Nominal angka tidak valid: '{val}'"}

    s_raw = clean_text(val)
    if not s_raw or s_raw in ("-", "—", "N/A", "null"):
        return {"value": None, "abs_value": None, "is_negative": False, "explicit_positive": False, "raw": s_raw, "valid": True, "error": ""}

    s = s_raw
    is_negative = False
    explicit_positive = False

    # Parentheses indicate negative: (500000) or (500,000.00)
    if s.startswith("(") and s.endswith(")"):
        is_negative = True
        s = s[1:-1].strip()

    # Strip trailing DB/CR markers if accidentally attached? Leave to DB/CR unless just trailing '-'
    if s.endswith("-"):
        is_negative = True
        s = s[:-1].strip()

    # Strip currency symbols
    s = re.sub(r"(rp\.?|idr|usd|eur|\$)", "", s, flags=re.IGNORECASE).strip()

    if s.startswith("-"):
        is_negative = True
        s = s[1:].strip()
    elif s.startswith("+"):
        explicit_positive = True
        s = s[1:].strip()

    # Remove spaces inside numbers
    s = s.replace(" ", "")

    if not s or not re.match(r"^[\d.,]+$", s):
        return {"value": None, "abs_value": None, "is_negative": False, "explicit_positive": False, "raw": s_raw, "valid": False, "error": f"Format nominal tidak valid: '{s_raw}'"}

    fmt = (amount_format or "auto").lower()
    normalized = s

    if "." in s and "," in s:
        # Whichever appears last is the decimal separator
        if s.rfind(",") > s.rfind("."):
            normalized = s.replace(".", "").replace(",", ".")
        else:
            normalized = s.replace(",", "")
    elif "." in s:
        if fmt == "id":
            # In Indonesian format, '.' is thousands separator unless unambiguous 1-2 decimal? Wait: 500.000 -> 500000
            if s.count(".") > 1 or re.match(r"^\d{1,3}(\.\d{3})+$", s):
                normalized = s.replace(".", "")
            elif re.match(r"^\d+\.\d{1,2}$", s):
                # Fallback if decimal with 1-2 digits slipped in
                normalized = s
            else:
                normalized = s.replace(".", "")
        elif fmt == "intl":
            normalized = s
        else:  # auto
            if s.count(".") > 1 or re.match(r"^\d{1,3}(\.\d{3})+$", s):
                normalized = s.replace(".", "")
            else:
                normalized = s
    elif "," in s:
        if fmt == "id":
            if s.count(",") > 1 or re.match(r"^\d{1,3}(,\d{3})+$", s):
                normalized = s.replace(",", "")
            else:
                normalized = s.replace(",", ".")
        elif fmt == "intl":
            if s.count(",") > 1 or re.match(r"^\d{1,3}(,\d{3})+$", s):
                normalized = s.replace(",", "")
            else:
                normalized = s.replace(",", ".")
        else:  # auto
            if s.count(",") > 1 or re.match(r"^\d{1,3}(,\d{3})+$", s):
                normalized = s.replace(",", "")
            else:
                normalized = s.replace(",", ".")

    try:
        dec = Decimal(normalized).quantize(Decimal("0.01"))
        if is_negative and dec > 0:
            dec = -dec
        return {
            "value": dec,
            "abs_value": abs(dec),
            "is_negative": dec < 0 or is_negative,
            "explicit_positive": explicit_positive,
            "raw": s_raw,
            "valid": True,
            "error": "",
        }
    except (InvalidOperation, ValueError):
        return {"value": None, "abs_value": None, "is_negative": False, "explicit_positive": False, "raw": s_raw, "valid": False, "error": f"Gagal mengurai nominal '{s_raw}'"}


def resolve_debit_credit(
    amount_res: dict | None,
    debit_res: dict | None,
    credit_res: dict | None,
    db_cr_raw: Any,
    journal_raw: Any,
    rules: dict | None,
    sheet_has_negative_amounts: bool = False,
) -> dict:
    """
    Resolve final (amount_abs: Decimal | None, db_cr: 'DB'|'CR'|'', warnings: list[str]).
    Supports:
    1. Separate Debit Amount & Credit Amount columns
    2. Explicit DB/CR indicator column
    3. Signed Amount (+/- or parentheses)
    4. Profile transaction code rules
    Never fabricates DB/CR if undetermined; flags warning instead.
    """
    rules = rules or {}
    warnings: list[str] = []

    debit_tokens = {t.upper() for t in rules.get("debit_tokens", ["DB", "DR", "D", "DEBIT", "DEBET", "KELUAR"])}
    credit_tokens = {t.upper() for t in rules.get("credit_tokens", ["CR", "KR", "C", "K", "CREDIT", "KREDIT", "MASUK"])}

    # Case 1: Split Debit & Credit columns exist and at least one is provided/mapped
    has_split = (debit_res is not None) or (credit_res is not None)
    if has_split and (amount_res is None or amount_res.get("value") is None):
        d_val = debit_res.get("abs_value") if (debit_res and debit_res.get("valid")) else None
        c_val = credit_res.get("abs_value") if (credit_res and credit_res.get("valid")) else None

        if debit_res and not debit_res.get("valid"):
            warnings.append(debit_res["error"])
        if credit_res and not credit_res.get("valid"):
            warnings.append(credit_res["error"])

        d_nz = d_val is not None and d_val > 0
        c_nz = c_val is not None and c_val > 0

        if d_nz and c_nz:
            warnings.append("Kolom Debit dan Credit sama-sama bernilai > 0 pada satu baris.")
            return {"amount": d_val, "db_cr": "", "warnings": warnings}
        if d_nz:
            return {"amount": d_val, "db_cr": "DB", "warnings": warnings}
        if c_nz:
            return {"amount": c_val, "db_cr": "CR", "warnings": warnings}
        if d_val == Decimal("0.00") or c_val == Decimal("0.00"):
            warnings.append("Nilai Debit/Credit bernilai nol (0).")
            return {"amount": Decimal("0.00"), "db_cr": "", "warnings": warnings}
        warnings.append("Nominal Debit dan Credit kosong.")
        return {"amount": None, "db_cr": "", "warnings": warnings}

    # Case 2: Single Amount column
    if not amount_res or not amount_res.get("valid"):
        if amount_res and amount_res.get("error"):
            warnings.append(amount_res["error"])
        else:
            warnings.append("Nominal transaksi kosong atau tidak valid.")
        return {"amount": None, "db_cr": "", "warnings": warnings}

    amt_val = amount_res.get("value")
    abs_val = amount_res.get("abs_value")
    if amt_val is None:
        warnings.append("Nominal transaksi kosong.")
        return {"amount": None, "db_cr": "", "warnings": warnings}

    # Check explicit DB/CR column
    db_cr_str = clean_text(db_cr_raw).upper()
    if db_cr_str:
        if db_cr_str in debit_tokens:
            return {"amount": abs_val, "db_cr": "DB", "warnings": warnings}
        if db_cr_str in credit_tokens:
            return {"amount": abs_val, "db_cr": "CR", "warnings": warnings}
        warnings.append(f"Nilai penanda DB/CR tidak dikenali: '{db_cr_str}'.")
        return {"amount": abs_val, "db_cr": "", "warnings": warnings}

    # Check signed convention
    mode = rules.get("mode", "auto")
    if amount_res.get("is_negative"):
        neg_is = rules.get("negative_is", "DB")
        return {"amount": abs_val, "db_cr": neg_is, "warnings": warnings}

    if mode == "signed_amount" or sheet_has_negative_amounts or amount_res.get("explicit_positive"):
        pos_is = rules.get("positive_is", "CR")
        return {"amount": abs_val, "db_cr": pos_is, "warnings": warnings}

    # Check transaction code rules if present
    code_map = rules.get("code_map", {})
    j_code = clean_text(journal_raw).upper()
    if j_code and j_code in code_map:
        return {"amount": abs_val, "db_cr": code_map[j_code], "warnings": warnings}

    # Cannot determine DB/CR reliably
    warnings.append("Klasifikasi DB/CR tidak tersedia atau tidak dapat dipastikan.")
    return {"amount": abs_val, "db_cr": "", "warnings": warnings}
