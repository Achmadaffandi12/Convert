import re
import unicodedata


DEFAULT_HEADER_DICTIONARY = [
    {
        "source_name": "Posting Date",
        "target_name": "Posting Date",
        "required": True,
        "enabled": True,
        "aliases": [
            "transaction date",
            "trx date",
            "post date",
            "tx date",
            "tanggal transaksi",
            "tgl transaksi",
            "tanggal posting",
            "tgl posting",
            "tanggal",
            "tgl",
            "date",
            "trans date",
        ],
    },
    {
        "source_name": "Effective Date",
        "target_name": "Effective Date",
        "required": False,
        "enabled": True,
        "aliases": [
            "value date",
            "valuta date",
            "val date",
            "tgl efektif",
            "tanggal efektif",
            "tanggal valuta",
            "effective",
        ],
    },
    {
        "source_name": "Branch",
        "target_name": "Branch",
        "required": False,
        "enabled": True,
        "aliases": [
            "branch code",
            "kode cabang",
            "cabang",
            "cbg",
            "branch id",
            "unit",
        ],
    },
    {
        "source_name": "Journal",
        "target_name": "Journal",
        "required": False,
        "enabled": True,
        "aliases": [
            "journal code",
            "journal no",
            "journal id",
            "transaction code",
            "trx code",
            "kode jurnal",
            "kode transaksi",
            "ref",
            "ref no",
            "reference",
            "no referensi",
        ],
    },
    {
        "source_name": "Transaction Description",
        "target_name": "Transaction Description",
        "required": True,
        "enabled": True,
        "aliases": [
            "description",
            "transaction details",
            "trx description",
            "details",
            "keterangan",
            "deskripsi",
            "uraian",
            "narrative",
            "memo",
            "remark",
            "remarks",
            "berita",
            "particulars",
        ],
    },
    {
        "source_name": "Amount",
        "target_name": "Amount",
        "required": True,
        "enabled": True,
        "aliases": [
            "transaction amount",
            "trx amount",
            "nominal",
            "jumlah",
            "mutasi",
            "net amount",
            "value",
            "total amount",
        ],
    },
    {
        "source_name": "Debit Amount",
        "target_name": "Debit Amount",
        "required": False,
        "enabled": True,
        "aliases": [
            "debit",
            "debet",
            "mutasi debet",
            "mutasi debit",
            "dr",
            "withdrawal",
            "keluar",
            "debit amt",
        ],
    },
    {
        "source_name": "Credit Amount",
        "target_name": "Credit Amount",
        "required": False,
        "enabled": True,
        "aliases": [
            "credit",
            "kredit",
            "mutasi kredit",
            "mutasi credit",
            "cr",
            "deposit",
            "masuk",
            "credit amt",
        ],
    },
    {
        "source_name": "DB/CR",
        "target_name": "DB/CR",
        "required": False,
        "enabled": True,
        "aliases": [
            "dr/cr",
            "d/c",
            "type",
            "trx type",
            "mutasi type",
            "tipe",
            "jenis",
            "indicator",
            "dk",
            "db cr",
        ],
    },
    {
        "source_name": "Balance",
        "target_name": "Balance",
        "required": False,
        "enabled": True,
        "aliases": [
            "running balance",
            "ending balance",
            "closing balance",
            "saldo",
            "saldo akhir",
            "available balance",
        ],
    },
]


def normalize_header(text: object, case_sensitive: bool = False, trim_whitespace: bool = True) -> str:
    """Normalize a header string by cleaning whitespace, tabs, newlines, and casing."""
    if text is None:
        return ""
    s = str(text)
    s = unicodedata.normalize("NFKC", s)
    s = s.replace("\xa0", " ").replace("\t", " ").replace("\r", " ").replace("\n", " ")
    s = re.sub(r"\s+", " ", s)
    if trim_whitespace:
        s = s.strip()
    if not case_sensitive:
        s = s.lower()
    return s


def normalize_loose(text: object) -> str:
    """Secondary loose normalization removing punctuation like underscores, colons, dashes."""
    base = normalize_header(text, case_sensitive=False, trim_whitespace=True)
    cleaned = re.sub(r"[_\-:;.,()\[\]]+", " ", base)
    return re.sub(r"\s+", " ", cleaned).strip()


def build_alias_lookup(header_configs: list | None = None, case_sensitive: bool = False) -> tuple[dict, dict, list]:
    """
    Build lookup maps from normalized header names/aliases to target definitions.
    Returns (exact_lookup, loose_lookup, normalized_configs).
    """
    configs = header_configs if header_configs else DEFAULT_HEADER_DICTIONARY
    exact_lookup: dict[str, dict] = {}
    loose_lookup: dict[str, dict] = {}
    active_configs: list[dict] = []

    for item in configs:
        if not item.get("enabled", True):
            continue
        source_name = (item.get("source_name") or "").strip()
        target_name = (item.get("target_name") or "").strip()
        if not source_name or not target_name:
            continue
        required = bool(item.get("required", False))
        aliases = item.get("aliases") or []
        entry = {
            "source_name": source_name,
            "target_name": target_name,
            "required": required,
            "aliases": list(aliases),
        }
        active_configs.append(entry)

        candidates = [source_name] + [str(a) for a in aliases if str(a).strip()]
        # Also include target_name itself as fallback alias
        if target_name not in candidates:
            candidates.append(target_name)

        for idx, cand in enumerate(candidates):
            norm = normalize_header(cand, case_sensitive=case_sensitive, trim_whitespace=True)
            if norm and norm not in exact_lookup:
                exact_lookup[norm] = {
                    "target_name": target_name,
                    "required": required,
                    "configured_source": source_name,
                    "is_primary": idx == 0,
                }
            loose = normalize_loose(cand)
            if loose and loose not in loose_lookup:
                loose_lookup[loose] = {
                    "target_name": target_name,
                    "required": required,
                    "configured_source": source_name,
                    "is_primary": idx == 0,
                }

    return exact_lookup, loose_lookup, active_configs
