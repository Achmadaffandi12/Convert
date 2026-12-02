import csv
import os
import openpyxl
import xlwt

SAMPLE_DIR = os.path.dirname(os.path.abspath(__file__))


def create_samples():
    # 1. Multi-segment repeated headers with reordered columns & extra info rows (.xlsx)
    wb1 = openpyxl.Workbook()
    ws1 = wb1.active
    ws1.title = "Statement"
    ws1.append(["CORPORATE BANK INDONESIA"])
    ws1.append(["Account Number: 8800-1234-5678", None, "Statement Period: 01/12/2026 - 31/12/2026"])
    ws1.append([])
    ws1.append([None, None, "Posting Date", "Effective Date", "Branch", "Journal", "Description", "Amount", "DB/CR", "Balance"])
    ws1.append([None, None, "01/12/2026", "01/12/2026", "001", "TRF01", "Transfer Pembayaran Vendor A", "1.500.000,00", "DB", "28.500.000,00"])
    ws1.append([None, None, "02/12/2026", "02/12/2026", "001", "CR002", "Penerimaan Invoice #1024", "5.000.000,00", "CR", "33.500.000,00"])
    ws1.append([])
    ws1.append(["Page 1 of 2"])
    ws1.append(["Account Summary Continuation"])
    ws1.append(["Description", "Amount", "Posting Date", "Balance", "DB/CR", "Effective Date"])
    ws1.append(["Account Maintenance Fee", "50.000,00", "05/12/2026", "33.450.000,00", "DB", "05/12/2026"])
    ws1.append(["Pembayaran Listrik Kantor", "750.000,00", "10/12/2026", "32.700.000,00", "DB", "10/12/2026"])

    ws_sum = wb1.create_sheet("Ringkasan")
    ws_sum.append(["Account Summary", "Value"])
    ws_sum.append(["Opening Balance", "30.000.000,00"])
    ws_sum.append(["Closing Balance", "32.700.000,00"])
    wb1.save(os.path.join(SAMPLE_DIR, "sample_repeated_headers_multi_sheet.xlsx"))

    # 2. Split Debit & Credit columns (.xlsx)
    wb2 = openpyxl.Workbook()
    ws2 = wb2.active
    ws2.title = "Mutasi"
    ws2.append(["Laporan Mutasi Rekening"])
    ws2.append(["Tanggal Transaksi", "Cabang", "Keterangan", "Debit", "Credit", "Saldo"])
    ws2.append(["14/12/2026", "JKT01", "Pembelian Perlengkapan Kantor", "450.000,00", "", "19.550.000,00"])
    ws2.append(["15/12/2026", "JKT01", "Pelunasan Piutang PT Maju", "", "3.200.000,00", "22.750.000,00"])
    wb2.save(os.path.join(SAMPLE_DIR, "sample_split_debit_credit.xlsx"))

    # 3. Legacy Excel 97-2003 (.xls)
    wb3 = xlwt.Workbook()
    ws3 = wb3.add_sheet("Statement")
    ws3.write(0, 0, "Bank Statement Legacy XLS")
    ws3.write(2, 0, "Posting Date")
    ws3.write(2, 1, "Transaction Details")
    ws3.write(2, 2, "Amount")
    ws3.write(2, 3, "DB/CR")
    ws3.write(2, 4, "Balance")
    ws3.write(3, 0, "18/12/2026")
    ws3.write(3, 1, "Gaji Karyawan Desember")
    ws3.write(3, 2, "8500000")
    ws3.write(3, 3, "DB")
    ws3.write(3, 4, "14250000")
    wb3.save(os.path.join(SAMPLE_DIR, "sample_legacy_97_2003.xls"))

    # 4. International CSV (.csv)
    with open(os.path.join(SAMPLE_DIR, "sample_international.csv"), "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["Transaction Date", "Value Date", "Reference", "Description", "Amount", "Balance"])
        w.writerow(["12/20/2026", "12/20/2026", "WIRE-901", "Cloud Hosting Subscription", "-1,200.00", "48,800.00"])
        w.writerow(["12/21/2026", "12/21/2026", "DEP-204", "International Client Remittance", "12,500.00", "61,300.00"])


if __name__ == "__main__":
    create_samples()
    print("Sample files created successfully in", SAMPLE_DIR)
