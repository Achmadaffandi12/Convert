# BANK STATEMENT CONVERTER

Aplikasi web berbasis Python Flask untuk mengonversi berbagai format rekening koran / bank statement (`.xlsx`, `.xls`, `.csv`) dari berbagai bank menjadi satu format Excel **Master Template 9 Kolom** yang seragam, lengkap dengan deteksi header otomatis, deteksi header berulang, segmentasi dinamis, validasi, audit trail, dan manajemen profil bank.

---

## Fitur Utama

1. **Master Template 9 Kolom Standar**:
   `Posting Date | Effective Date | Branch | (Empty Column) | Journal | Transaction Description | Amount | DB/CR | Balance`
   - Kolom ke-4 selalu dipertahankan kosong sebagai separator.
   - Metadata audit tidak dicampur ke dalam 9 kolom utama.
2. **Automatic Header Name Detection**:
   - Memindai seluruh baris dan kolom worksheet tanpa memerlukan input nomor baris header.
   - Menangani perbedaan kapitalisasi, spasi berlebih, tab, dan alias variasi penamaan header.
3. **Repeated Header Detection & Dynamic Column Mapping**:
   - Mendeteksi seluruh kemunculan header berulang dalam satu worksheet.
   - Membaca transaksi hingga baris terakhir dengan pemetaan posisi kolom independen per segmen.
   - Mempertahankan urutan sumber dan tidak melakukan deduplikasi otomatis pada transaksi bernilai sama.
4. **Bank Format Profiles & Automatic Profile Recognition**:
   - Simpan, edit, duplikasi, aktifkan/nonaktifkan, atur default, dan uji profil pada file contoh.
5. **Data Cleaning, Standardisasi & Audit Trail**:
   - Standardisasi tanggal ke `DD/MM/YYYY` (dengan deteksi tanggal ambigu seperti `03/04/2026`).
   - Standardisasi nominal format Indonesia (`1.000.000,00`) maupun internasional (`1,000,000.00`), kurung `(500000)`, dan tanda negatif.
   - Penentuan `DB/CR` dari kolom terpisah (`Debit`/`Credit`), kolom `DB/CR`, nominal bertanda `+/-`, atau ditandai untuk Review bila tidak dapat dipastikan.
   - Tabel `transaction_audit` menyimpan `source_file`, `source_sheet`, `source_row`, `detected_header_row`, `source_segment`, `source_column_mapping`, dan `processing_status`.
6. **Export Lengkap**:
   - Export Excel (`.xlsx`) dengan header bold, freeze pane, auto-filter, lebar kolom otomatis.
   - Export CSV (`.csv`) dan Validation & Audit Report (`.xlsx`).

---

## Struktur Proyek

```text
Konversi/
├── app.py
├── config.py
├── pytest.ini
├── requirements.txt
├── README.md
├── database/
│   ├── db.py
│   ├── schema.sql
│   └── migrations/
├── modules/
│   ├── file_reader.py
│   ├── header_normalizer.py
│   ├── header_detector.py
│   ├── column_mapper.py
│   ├── profile_manager.py
│   ├── data_cleaner.py
│   ├── validator.py
│   ├── audit_manager.py
│   ├── transaction_processor.py
│   └── excel_exporter.py
├── routes/
│   ├── dashboard.py
│   ├── upload.py
│   ├── mapping.py
│   ├── preview.py
│   ├── profiles.py
│   ├── history.py
│   └── settings.py
├── templates/
├── static/
├── samples/
├── uploads/
├── exports/
├── logs/
└── tests/
```

---

## Panduan Instalasi & Menjalankan di Windows

### 1. Persiapan Python Virtual Environment

Buka Command Prompt (CMD) atau PowerShell di direktori proyek:

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

*(Jika menggunakan CMD, aktifkan virtual environment dengan `venv\Scripts\activate.bat`)*

### 2. Menjalankan Aplikasi

```powershell
.\venv\Scripts\python.exe app.py
```

Buka browser dan akses:

`http://127.0.0.1:5000`

### 3. File Contoh untuk Pengujian

Folder `samples/` berisi contoh file siap uji:
- `sample_repeated_headers_multi_sheet.xlsx` (Multi-worksheet, header mulai kolom C, header berulang dengan urutan kolom berubah)
- `sample_split_debit_credit.xlsx` (Kolom Debit dan Credit terpisah)
- `sample_legacy_97_2003.xls` (Format Excel 97–2003 `.xls`)
- `sample_international.csv` (Format CSV dengan nominal bertanda negatif/positif internasional)

### 4. Menjalankan Unit & Integration Tests (`pytest`)

```powershell
.\venv\Scripts\python.exe -m pytest -v
```
