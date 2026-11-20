"""
Katalog aturan Data Quality (BLUEPRINT §10) + pencatat hasil pengukuran.

Setiap aturan diukur DUA kali per sumber:
  stage = 'raw'   -> pada data mentah (sebelum pipeline)
  stage = 'clean' -> pada data yang siap dimuat (sesudah pipeline)
skor = baris lolos / baris diperiksa x 100%. Selisih raw vs clean = nilai tambah pipeline.
"""

from __future__ import annotations

import psycopg

# rule_id: (dimensi, sumber, deskripsi, ambang %, kritis?, tindakan bila gagal)
RULES = {
    "C01": ("Completeness", "S1", "payment_method terisi", 99, False, "isi 'Tidak diketahui' + tandai"),
    "C02": ("Completeness", "S2", "tanggal, menu, qty, harga terisi", 99, True, "karantina"),
    "C03": ("Completeness", "S4", "teks ulasan terisi", 85, False, "simpan sebagai ulasan rating-saja"),
    "C04": ("Completeness", "S5", "24 jam/hari tanpa nilai kosong", 100, True, "hentikan pipeline"),
    "V01": ("Validity", "S1-S3", "0 < qty <= 50", 100, True, "karantina transaksi"),
    "V02": ("Validity", "S4", "rating bilangan 1..5", 100, True, "perbaiki teks atau karantina"),
    "V03": ("Validity", "S1-S3", "waktu dalam jam buka & tidak di masa depan", 100, True, "karantina"),
    "V04": ("Validity", "S1-S2", "nomor HP sesuai pola seluler Indonesia (E.164)", 95, False, "kosongkan + tandai"),
    "U01": ("Uniqueness", "S1-S2", "tidak ada transaksi/baris dobel", 100, True, "buang duplikat"),
    "U02": ("Uniqueness", "S3", "order_id unik lintas file ekspor", 100, True, "ambil satu"),
    "U03": ("Uniqueness", "S4", "ulasan unik (penulis+teks+outlet+hari)", 100, True, "buang duplikat"),
    "U04": ("Uniqueness", "S1-S2", "satu pelanggan = satu identitas", 100, True, "gabungkan -> golden record"),
    "K01": ("Consistency", "S2", "Total = Qty x Harga", 99, False, "hitung ulang + tandai"),
    "K02": ("Consistency", "S2-S3", "nama menu terpetakan ke master", 98, True, "antrean steward / karantina"),
    "K03": ("Consistency", "S3-S4", "nama outlet terpetakan ke master", 100, True, "antrean steward"),
    "K04": ("Consistency", "S3", "semua waktu dalam WIB", 100, True, "konversi otomatis"),
    "A01": ("Accuracy", "S1-S2", "harga sesuai master pada tanggal transaksi", 98, False, "tandai selisih"),
    "A02": ("Accuracy", "S3", "subtotal = jumlah (qty x harga item)", 99, False, "hitung ulang + tandai"),
    "T01": ("Timeliness", "RT", "latensi commit -> DW <= 1 detik", 99, False, "alert"),
    "T02": ("Timeliness", "Batch", "setiap outlet punya data sampai hari bisnis terakhir", 100, False, "alert"),
}


class DQRecorder:
    def __init__(self, conn: psycopg.Connection, run_id: int):
        self.conn, self.run_id = conn, run_id
        self.rows: list[tuple] = []
        with conn.cursor() as cur:
            for rid, (dim, src, desc, thr, crit, act) in RULES.items():
                cur.execute(
                    "INSERT INTO gov.dq_rule (rule_id, dimension, source, description, threshold, critical, action)"
                    " VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (rule_id) DO UPDATE SET dimension=EXCLUDED.dimension,"
                    " source=EXCLUDED.source, description=EXCLUDED.description, threshold=EXCLUDED.threshold,"
                    " critical=EXCLUDED.critical, action=EXCLUDED.action", (rid, dim, src, desc, thr, crit, act))
        conn.commit()

    def record(self, rule_id: str, source: str, stage: str, checked: int, passed: int) -> float:
        checked, passed = int(checked), int(passed)
        score = 100.0 if checked == 0 else round(passed / checked * 100, 2)
        ok = score >= RULES[rule_id][3]
        self.rows.append((self.run_id, rule_id, source, stage, checked, passed, score, ok))
        flag = "OK " if ok else "!! "
        print(f"    DQ {flag}{rule_id} {source} {stage:<5} {passed:>8}/{checked:<8} = {score:6.2f}%  "
              f"({RULES[rule_id][0]}: {RULES[rule_id][2]})", flush=True)
        return score

    def flush(self) -> None:
        with self.conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO gov.dq_result (run_id, rule_id, source, stage, checked, passed, score, passed_threshold)"
                " VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (run_id, rule_id, source, stage) DO UPDATE SET"
                " checked=EXCLUDED.checked, passed=EXCLUDED.passed, score=EXCLUDED.score,"
                " passed_threshold=EXCLUDED.passed_threshold", self.rows)
        self.conn.commit()
        self.rows.clear()

    def gate(self) -> list[str]:
        """Aturan KRITIS yang masih gagal SETELAH pembersihan -> pipeline tidak boleh memuat data."""
        failed = [f"{r[1]}/{r[2]}={r[6]}%" for r in self.rows if r[3] == "clean" and not r[7] and RULES[r[1]][4]]
        return failed
