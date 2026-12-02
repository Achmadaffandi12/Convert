import json
from datetime import datetime, timezone

from database.db import BankProfile, db
from database.migrations.runner import compute_profile_signature
from .file_reader import SheetData
from .header_detector import detect_headers_in_sheet
from .header_normalizer import normalize_header


def validate_header_config(header_config: dict) -> tuple[bool, str]:
    """Validate structured header mapping JSON before saving a BankProfile."""
    if not isinstance(header_config, dict):
        return False, "Konfigurasi header harus berupa JSON object."
    headers = header_config.get("headers")
    if not isinstance(headers, list) or len(headers) == 0:
        return False, "Minimal harus ada satu konfigurasi header."

    has_desc = False
    has_date = False
    has_amount = False
    for item in headers:
        src = (item.get("source_name") or "").strip()
        tgt = (item.get("target_name") or "").strip()
        if not src or not tgt:
            return False, "Setiap baris mapping harus memiliki Source Header dan Target Header."
        if tgt == "Posting Date":
            has_date = True
        if tgt == "Transaction Description":
            has_desc = True
        if tgt in ("Amount", "Debit Amount", "Credit Amount"):
            has_amount = True

    if not (has_date and has_desc and has_amount):
        return (
            False,
            "Profil minimal harus memetakan Posting Date, Transaction Description, dan Amount (atau Debit/Credit Amount).",
        )
    return True, ""


def list_profiles(active_only: bool = False) -> list[BankProfile]:
    session = db.session
    query = session.query(BankProfile)
    if active_only:
        query = query.filter(BankProfile.is_active == True)  # noqa: E712
    return query.order_by(BankProfile.is_default.desc(), BankProfile.bank_name.asc()).all()


def get_profile(profile_id: int) -> BankProfile | None:
    if not profile_id:
        return None
    return db.session.get(BankProfile, profile_id)


def create_profile(data: dict) -> tuple[BankProfile | None, str]:
    header_cfg = data.get("header_mapping")
    if isinstance(header_cfg, str):
        header_cfg = json.loads(header_cfg)
    ok, err = validate_header_config(header_cfg)
    if not ok:
        return None, err

    session = db.session
    is_default = bool(data.get("is_default", False))
    if is_default:
        session.query(BankProfile).update({BankProfile.is_default: False})

    sig = compute_profile_signature(header_cfg.get("headers", []))
    profile = BankProfile(
        bank_name=(data.get("bank_name") or "").strip() or "Unnamed Bank",
        profile_name=(data.get("profile_name") or "").strip() or "Custom Profile",
        description=(data.get("description") or "").strip(),
        header_mapping=json.dumps(header_cfg),
        date_format=data.get("date_format") or "auto",
        amount_format=data.get("amount_format") or "auto",
        debit_credit_rules=json.dumps(data.get("debit_credit_rules") or {}),
        sheet_name=(data.get("sheet_name") or "").strip(),
        profile_signature=sig,
        is_default=is_default,
        is_active=bool(data.get("is_active", True)),
    )
    session.add(profile)
    session.commit()
    return profile, ""


def update_profile(profile_id: int, data: dict) -> tuple[BankProfile | None, str]:
    session = db.session
    profile = session.get(BankProfile, profile_id)
    if not profile:
        return None, "Profil tidak ditemukan."

    header_cfg = data.get("header_mapping")
    if isinstance(header_cfg, str):
        header_cfg = json.loads(header_cfg)
    if header_cfg is not None:
        ok, err = validate_header_config(header_cfg)
        if not ok:
            return None, err
        profile.header_mapping = json.dumps(header_cfg)
        profile.profile_signature = compute_profile_signature(header_cfg.get("headers", []))

    if "bank_name" in data:
        profile.bank_name = (data["bank_name"] or "").strip() or profile.bank_name
    if "profile_name" in data:
        profile.profile_name = (data["profile_name"] or "").strip() or profile.profile_name
    if "description" in data:
        profile.description = (data["description"] or "").strip()
    if "date_format" in data:
        profile.date_format = data["date_format"] or "auto"
    if "amount_format" in data:
        profile.amount_format = data["amount_format"] or "auto"
    if "debit_credit_rules" in data:
        rules = data["debit_credit_rules"]
        profile.debit_credit_rules = json.dumps(rules) if isinstance(rules, dict) else (rules or "{}")
    if "sheet_name" in data:
        profile.sheet_name = (data["sheet_name"] or "").strip()
    if "is_active" in data:
        profile.is_active = bool(data["is_active"])
    if data.get("is_default"):
        session.query(BankProfile).filter(BankProfile.id != profile.id).update({BankProfile.is_default: False})
        profile.is_default = True
    elif "is_default" in data:
        profile.is_default = False

    profile.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
    session.commit()
    return profile, ""


def duplicate_profile(profile_id: int) -> BankProfile | None:
    session = db.session
    orig = session.get(BankProfile, profile_id)
    if not orig:
        return None
    copy_prof = BankProfile(
        bank_name=orig.bank_name,
        profile_name=f"{orig.profile_name} (Copy)",
        description=orig.description,
        header_mapping=orig.header_mapping,
        date_format=orig.date_format,
        amount_format=orig.amount_format,
        debit_credit_rules=orig.debit_credit_rules,
        sheet_name=orig.sheet_name,
        profile_signature=orig.profile_signature,
        is_default=False,
        is_active=orig.is_active,
    )
    session.add(copy_prof)
    session.commit()
    return copy_prof


def delete_profile(profile_id: int) -> bool:
    session = db.session
    prof = session.get(BankProfile, profile_id)
    if not prof:
        return False
    session.delete(prof)
    session.commit()
    return True


def match_profiles_for_sheet(sheet: SheetData, profiles: list[BankProfile] | None = None) -> list[dict]:
    """
    Evaluate all active bank profiles against a worksheet and return ranked match results
    including confidence score, matched columns, changed columns, missing columns, and warnings.
    """
    if profiles is None:
        profiles = list_profiles(active_only=True)

    results = []
    for prof in profiles:
        cfg = prof.get_header_config()
        headers_cfg = cfg.get("headers", [])
        det_opts = cfg.get("header_detection", {})

        detected = detect_headers_in_sheet(
            sheet,
            header_configs=headers_cfg,
            case_sensitive=bool(det_opts.get("case_sensitive", False)),
            trim_whitespace=bool(det_opts.get("trim_whitespace", True)),
            allow_repeated_headers=bool(det_opts.get("allow_repeated_headers", True)),
        )

        if not detected:
            results.append(
                {
                    "profile_id": prof.id,
                    "bank_name": prof.bank_name,
                    "profile_name": prof.profile_name,
                    "confidence": 0.0,
                    "is_confident": False,
                    "headers_found": 0,
                    "matched_columns": [],
                    "changed_columns": [],
                    "missing_columns": [h["source_name"] for h in headers_cfg if h.get("required")],
                    "extra_columns": [],
                    "structure_warning": True,
                    "warning_message": "Tidak ada baris header yang cocok dengan profil ini.",
                    "date_format": prof.date_format,
                    "amount_format": prof.amount_format,
                }
            )
            continue

        primary_hdr = detected[0]
        matched_targets = {v["target_name"]: v for v in primary_hdr.column_mapping.values()}
        expected_headers = [h for h in headers_cfg if h.get("enabled", True)]
        req_headers = [h for h in expected_headers if h.get("required")]
        opt_headers = [h for h in expected_headers if not h.get("required")]

        req_matched = sum(1 for h in req_headers if h["target_name"] in matched_targets)
        opt_matched = sum(1 for h in opt_headers if h["target_name"] in matched_targets)

        req_ratio = req_matched / max(len(req_headers), 1)
        opt_ratio = opt_matched / max(len(opt_headers), 1)

        matched_list = []
        changed_list = []
        for h in expected_headers:
            tgt = h["target_name"]
            if tgt in matched_targets:
                actual = matched_targets[tgt]
                matched_list.append(
                    {
                        "expected": h["source_name"],
                        "actual": actual["source_header"],
                        "target": tgt,
                        "col_letter": actual["col_letter"],
                    }
                )
                if normalize_header(h["source_name"]) != normalize_header(actual["source_header"]):
                    changed_list.append(
                        f"'{h['source_name']}' dikenali via alias '{actual['source_header']}' -> {tgt}"
                    )

        missing_list = [h["source_name"] for h in expected_headers if h["target_name"] not in matched_targets]
        missing_req = [h["source_name"] for h in req_headers if h["target_name"] not in matched_targets]
        extra_list = [u["source_header"] for u in primary_hdr.unmapped_columns]

        # Column order check
        expected_order = [h["target_name"] for h in expected_headers if h["target_name"] in matched_targets]
        actual_order = [v["target_name"] for _, v in sorted(primary_hdr.column_mapping.items())]
        order_score = 1.0 if expected_order == actual_order else 0.7

        sheet_hint_bonus = 0.05 if prof.sheet_name and normalize_header(prof.sheet_name) in normalize_header(sheet.name) else 0.0
        coverage_ratio = len(matched_targets) / max(len(expected_headers), 1)

        raw_score = (
            0.50 * req_ratio
            + 0.20 * opt_ratio
            + 0.15 * coverage_ratio
            + 0.10 * order_score
            + sheet_hint_bonus
        )
        confidence_pct = round(min(raw_score, 1.0) * 100, 1)

        structure_warning = len(missing_req) > 0 or confidence_pct < 65.0
        is_confident = len(missing_req) == 0 and confidence_pct >= 68.0
        warning_msg = ""
        if missing_req:
            warning_msg = f"Header wajib tidak ditemukan: {', '.join(missing_req)}."
        elif confidence_pct < 68.0:
            warning_msg = "Struktur kolom berubah cukup signifikan dibanding profil tersimpan; periksa mapping sebelum proses."

        results.append(
            {
                "profile_id": prof.id,
                "bank_name": prof.bank_name,
                "profile_name": prof.profile_name,
                "confidence": confidence_pct,
                "is_confident": is_confident,
                "headers_found": len(detected),
                "matched_columns": matched_list,
                "changed_columns": changed_list,
                "missing_columns": missing_list,
                "extra_columns": extra_list,
                "structure_warning": structure_warning,
                "warning_message": warning_msg,
                "date_format": prof.date_format,
                "amount_format": prof.amount_format,
            }
        )

    results.sort(key=lambda r: (r["is_confident"], r["confidence"]), reverse=True)
    return results
