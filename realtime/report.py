"""
Laporan pengujian jalur realtime (indikator mengikuti materi Realtime Data Processing):
  1. Latensi  : commit di POS -> diterima processor (notify) dan ujung-ke-ujung (masuk DW)
  2. Integritas: transaksi live di POS = event outbox = event diproses = baris DW (+ yang ditolak)
  3. Antrean NOTIFY: pg_notification_queue_usage()
Hasil T01 (Timeliness) juga dicatat ke gov.dq_result agar tampil di dashboard kualitas data.

Jalankan:  python -m realtime.report
"""

from __future__ import annotations

import os

import psycopg

POS_DSN = os.getenv("POS_DSN", "postgresql://postgres:kopinusa@localhost:5433/kopinusa_pos")
DW_DSN = os.getenv("DW_DSN", "postgresql://postgres:kopinusa@localhost:5434/kopinusa_dw")


def kategori(ms: float) -> str:
    return ("sangat baik (< 5 ms)" if ms < 5 else "baik (5-20 ms)" if ms < 20 else
            "cukup (20-100 ms)" if ms < 100 else "perlu diperiksa (> 100 ms)")


def main():
    with psycopg.connect(POS_DSN) as pos, psycopg.connect(DW_DSN) as dw:
        live = pos.execute("SELECT count(*) FROM pos.sales_transaction WHERE trx_id LIKE 'TRX-%%-L%%'").fetchone()[0]
        outbox, pending = pos.execute("SELECT count(*), count(*) FILTER (WHERE processed_at IS NULL)"
                                      " FROM pos.event_outbox").fetchone()
        queue = pos.execute("SELECT pg_notification_queue_usage()").fetchone()[0]
        n, loaded, rejected = dw.execute("SELECT count(*), count(*) FILTER (WHERE status='LOADED'),"
                                         " count(*) FILTER (WHERE status='REJECTED') FROM rt.event_log").fetchone()
        # transaksi live di DW, apa pun load_path-nya (batch berikutnya menulis ulang baris realtime -> 'batch')
        dw_rows = dw.execute("SELECT count(*) FROM dw.fact_transaction WHERE source_system = 'POS'"
                             " AND source_trx_id LIKE 'TRX-%%-L%%'").fetchone()[0]
        corrected = dw.execute("SELECT count(*) FROM rt.batch_correction c JOIN rt.event_log e USING (trx_id)"
                               " WHERE e.status = 'LOADED'").fetchone()[0]
        lat = dw.execute("""
            SELECT count(*), avg(latency_ms), percentile_cont(0.5) WITHIN GROUP (ORDER BY latency_ms),
                   percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms), max(latency_ms),
                   avg(e2e_ms), percentile_cont(0.95) WITHIN GROUP (ORDER BY e2e_ms),
                   count(*) FILTER (WHERE e2e_ms <= 1000)
            FROM rt.event_log WHERE via = 'notify'""").fetchone()

        print("=" * 66)
        print(" LAPORAN UJI REALTIME KopiNusa")
        print("=" * 66)
        print(" [1] LATENSI (event via NOTIFY)")
        if lat[0]:
            print(f"     jumlah event          : {lat[0]}")
            print(f"     latensi notifikasi    : rata2 {lat[1]:.2f} ms | median {lat[2]:.2f} ms | p95 {lat[3]:.2f} ms"
                  f" | maks {lat[4]:.2f} ms")
            print(f"     kategori (median)     : {kategori(lat[2])}")
            print(f"     ujung-ke-ujung (DW)   : rata2 {lat[5]:.2f} ms | p95 {lat[6]:.2f} ms")
        else:
            print("     belum ada event")
        print(" [2] INTEGRITAS")
        print(f"     transaksi live di POS : {live}")
        print(f"     event di outbox       : {outbox} (belum diproses: {pending})")
        print(f"     event diproses        : {n} = {loaded} masuk DW + {rejected} ditolak validasi")
        print(f"     transaksi live di DW  : {dw_rows}" + (f" (+ {corrected} dikoreksi batch: lihat rt.batch_correction)"
                                                         if corrected else ""))
        ok = live == outbox == n and loaded == dw_rows + corrected and pending == 0
        print(f"     status                : {'LULUS - tidak ada event hilang/ganda' if ok else 'PERIKSA'}")
        print(" [3] ANTREAN NOTIFY")
        print(f"     pg_notification_queue_usage() = {queue:.6f} ({queue * 100:.4f}% dari kapasitas)")
        print("=" * 66)

        if lat[0]:
            run_id = dw.execute("INSERT INTO gov.etl_run (pipeline, status, finished_at) VALUES "
                                "('realtime_check', 'SUCCESS', clock_timestamp()) RETURNING run_id").fetchone()[0]
            score = round(lat[7] / lat[0] * 100, 2)
            dw.execute("INSERT INTO gov.dq_result (run_id, rule_id, source, stage, checked, passed, score,"
                       " passed_threshold) VALUES (%s,'T01','RT','clean',%s,%s,%s,%s)",
                       (run_id, lat[0], lat[7], score, score >= 99))
            print(f" DQ T01 dicatat: {lat[7]}/{lat[0]} event <= 1 detik = {score}%")


if __name__ == "__main__":
    main()
