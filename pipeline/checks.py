"""Pemeriksaan otomatis untuk orkestrasi (dipanggil task Airflow, bisa juga dijalankan manual).

    python -m pipeline.checks sources                     # semua sumber bisa dijangkau? ada data baru?
    python -m pipeline.checks dq        [--trigger ID]    # run batch SUCCESS & tidak ada aturan kritis gagal?
    python -m pipeline.checks freshness [--trigger ID]    # mart ter-refresh & cocok dengan tabel fakta?

--trigger: penanda pemicu yang sama dengan variabel ETL_TRIGGER saat batch dijalankan (Airflow
mengisinya dengan run_id DAG). Dengan begitu pemeriksaan menilai run batch yang PERSIS dipicu oleh
DAG run tersebut, bukan sekadar run terakhir. Tanpa --trigger: run batch terakhir.

Kode keluar 0 = lolos, 1 = gagal (task Airflow ditandai gagal dan task berikutnya tidak dijalankan).
"""

from __future__ import annotations

import argparse
import sys

import psycopg
from pymongo import MongoClient

from pipeline.common import DW_DSN, EXTERNAL, MONGO_URI, POS_DSN, SOURCES

OK, FAIL, WARN = "OK   ", "GAGAL", "PERIK"
MARTS = ["daily_outlet_kpi", "hourly_load", "menu_engineering", "customer_voice", "weather_effect",
         "revenue_by_channel"]


def ribu(x) -> str:
    """Format angka gaya Indonesia: 162150 -> 162.150."""
    return f"{x:,}".replace(",", ".") if x is not None else "-"


def desimal(x: float) -> str:
    """Persen gaya Indonesia: 94.79 -> ' 94,79%'."""
    return f"{x:6.2f}%".replace(".", ",")


def line(status: str, item: str, detail: str) -> None:
    print(f"  [{status}] {item:<34} {detail}", flush=True)


# --------------------------------------------------------------------------- 1. sumber
def check_sources() -> int:
    print("== Cek sumber data sebelum ETL ==")
    failed = []
    dw = None
    try:
        dw = psycopg.connect(DW_DSN, connect_timeout=10)
        dw.execute("SELECT 1 FROM gov.etl_run LIMIT 1")
        line(OK, "Data Warehouse (dw-db)", "terhubung")
    except Exception as e:  # noqa: BLE001
        failed.append("DW")
        line(FAIL, "Data Warehouse (dw-db)", str(e).splitlines()[0])

    wm = {}
    done_files = set()
    if dw is not None:
        # sama dengan batch: watermark masa depan (data kotor) dibatasi ke waktu batch terakhir
        wm = dict(dw.execute("SELECT 'S1', least(last_value::timestamptz, updated_at)::text FROM gov.etl_watermark "
                             "WHERE source = 'S1'").fetchall())
        done_files = {r[0] for r in dw.execute("SELECT file_path FROM gov.etl_file_log")}

    try:  # S1 POS modern
        with psycopg.connect(POS_DSN, connect_timeout=10) as pos:
            n, last = pos.execute("SELECT count(*), max(updated_at) FROM pos.sales_transaction").fetchone()
            new = pos.execute("SELECT count(*) FROM pos.sales_transaction WHERE updated_at > %s::timestamptz",
                              (wm.get("S1", "1970-01-01"),)).fetchone()[0]
        line(OK, "S1 POS modern (PostgreSQL)", f"{ribu(n)} transaksi; {ribu(new)} baru/berubah sejak batch terakhir")
    except Exception as e:  # noqa: BLE001
        failed.append("S1")
        line(FAIL, "S1 POS modern (PostgreSQL)", str(e).splitlines()[0])

    for code, label, pattern in [("S2", "S2 ekspor Excel kasir lama", "legacy_pos_exports/*/*.xlsx"),
                                 ("S3", "S3 ekspor GoFood/GrabFood", "delivery_exports/*/*.json")]:
        folder = SOURCES / pattern.split("/")[0]
        if not folder.is_dir():
            failed.append(code)
            line(FAIL, label, f"folder {folder.relative_to(SOURCES.parent.parent)} tidak ditemukan")
            continue
        files = sorted(SOURCES.glob(pattern))
        new = [f for f in files if str(f.relative_to(SOURCES)) not in done_files]
        line(OK, label, f"{len(files)} berkas; {len(new)} berkas baru")

    try:  # S4 ulasan
        client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=10000)
        client.admin.command("ping")
        n = client["kopinusa_cx"]["reviews"].estimated_document_count()
        line(OK, "S4 ulasan pelanggan (MongoDB)", f"{ribu(n)} dokumen")
    except Exception as e:  # noqa: BLE001
        failed.append("S4")
        line(FAIL, "S4 ulasan pelanggan (MongoDB)", str(e).splitlines()[0][:90])

    weather = sorted((EXTERNAL / "weather").glob("open_meteo_*.json"))
    refs = [EXTERNAL / "reference" / f for f in
            ("libur_nasional_2026.csv", "product_alias_curated.csv", "outlet_alias_curated.csv")]
    missing = [p.name for p in refs if not p.is_file()]
    if len(weather) >= 3 and not missing:
        line(OK, "S5 cuaca & referensi", f"{len(weather)} snapshot cuaca, {len(refs)} berkas referensi")
    else:
        failed.append("S5")
        line(FAIL, "S5 cuaca & referensi", f"snapshot cuaca {len(weather)}/3; hilang: {', '.join(missing) or '-'}")

    if dw is not None:
        dw.close()
    if failed:
        print(f"== GAGAL: sumber tidak siap ({', '.join(failed)}). ETL tidak dijalankan agar data tidak setengah jadi. ==")
        return 1
    print("== Semua sumber siap ==")
    return 0


# --------------------------------------------------------------------------- bantu: cari run
def find_run(conn: psycopg.Connection, trigger: str | None):
    q = ("SELECT run_id, status, note, started_at, finished_at FROM gov.etl_run "
         "WHERE pipeline LIKE 'kopinusa_daily_batch%%'")
    params: tuple = ()
    if trigger:
        q += " AND note LIKE %s"
        params = (f"%{trigger}%",)
    return conn.execute(q + " ORDER BY run_id DESC LIMIT 1", params).fetchone()


# --------------------------------------------------------------------------- 2. kualitas data
def check_dq(trigger: str | None) -> int:
    print("== Verifikasi kualitas data hasil batch ==")
    with psycopg.connect(DW_DSN) as conn:
        run = find_run(conn, trigger)
        if run is None:
            print(f"== GAGAL: tidak ada run batch{' untuk pemicu ' + trigger if trigger else ''} ==")
            return 1
        run_id, status, note, started, finished = run
        print(f"  run #{run_id} | status {status} | {note or ''}")
        if status != "SUCCESS":
            print(f"== GAGAL: run #{run_id} berstatus {status} ==")
            return 1
        rows = conn.execute(
            "SELECT q.dimension, r.rule_id, r.source, r.score, q.threshold, q.critical, r.passed_threshold, "
            "raw.score FROM gov.dq_result r JOIN gov.dq_rule q USING (rule_id) "
            "LEFT JOIN gov.dq_result raw ON raw.run_id = r.run_id AND raw.rule_id = r.rule_id "
            "AND raw.source = r.source AND raw.stage = 'raw' "
            "WHERE r.run_id = %s AND r.stage = 'clean' ORDER BY q.dimension, r.rule_id, r.source", (run_id,)).fetchall()
        quarantined = conn.execute("SELECT count(*) FROM gov.quarantine_log WHERE run_id = %s", (run_id,)).fetchone()[0]

    if not rows:
        print(f"== GAGAL: run #{run_id} tidak punya hasil DQ ==")
        return 1
    crit_fail = [r for r in rows if r[5] and not r[6]]
    warn = [r for r in rows if not r[5] and not r[6]]
    dims: dict[str, list] = {}
    for dim, *_rest in rows:
        dims.setdefault(dim, [])
    for dim, rid, src, score, thr, crit, ok, raw in rows:
        dims[dim].append((float(raw) if raw is not None else None, float(score)))
    for dim, v in dims.items():
        raws = [a for a, _ in v if a is not None]
        clean = sum(b for _, b in v) / len(v)
        raw_txt = desimal(sum(raws) / len(raws)) if raws else "     -"
        line(OK if not any(r[0] == dim for r in crit_fail) else FAIL, dim,
             f"raw {raw_txt} -> clean {desimal(clean)}  ({len(v)} pengukuran)")
    for dim, rid, src, score, thr, crit, ok, raw in warn:
        line(WARN, f"{rid} {src} (tidak kritis)", f"{desimal(float(score)).strip()} < ambang {float(thr):.0f}%")
    lulus = len({r[1] for r in rows if r[6]} - {r[1] for r in rows if not r[6]})
    print(f"  aturan lulus ambang: {lulus}/{len({r[1] for r in rows})} | baris dikarantina run ini: {ribu(quarantined)}")
    if crit_fail:
        print("== GAGAL: aturan kritis di bawah ambang: " + ", ".join(f"{r[1]} {r[2]}" for r in crit_fail) + " ==")
        return 1
    print("== Kualitas data lolos (tidak ada aturan kritis yang gagal) ==")
    return 0


# --------------------------------------------------------------------------- 3. kesegaran mart
def check_freshness(trigger: str | None) -> int:
    print("== Cek kesegaran & konsistensi data mart ==")
    with psycopg.connect(DW_DSN) as conn:
        run = find_run(conn, trigger)
        if run is None or run[1] != "SUCCESS":
            print("== GAGAL: run batch yang dicek tidak ditemukan atau tidak sukses ==")
            return 1
        run_id = run[0]
        step = conn.execute("SELECT started_at, finished_at, rows_out FROM gov.etl_step_log "
                            "WHERE run_id = %s AND step = 'refresh_marts'", (run_id,)).fetchone()
        if step is None or step[1] is None:
            print(f"== GAGAL: run #{run_id} tidak me-refresh data mart ==")
            return 1
        cutoff = step[0]
        line(OK, "Refresh mart", f"run #{run_id}, selesai {step[1].astimezone():%d-%m-%Y %H:%M:%S}, {ribu(step[2])} baris")
        failed = []
        for m in MARTS:
            n = conn.execute(f"SELECT count(*) FROM mart.mv_{m}").fetchone()[0]  # nama dari daftar tetap di atas
            line(OK if n else FAIL, f"mart.{m}", f"{ribu(n)} baris")
            if not n:
                failed.append(m)

        # Rekonsiliasi mart vs fakta. Batas = awal refresh: hanya baris yang sudah ada di DW saat
        # snapshot refresh diambil (transaksi realtime yang masuk selama/sesudah refresh dikecualikan).
        recon = conn.execute("""
            WITH f AS (SELECT * FROM dw.fact_transaction WHERE NOT is_cancelled
                         AND trx_ts <= %(c)s AND loaded_at <= %(c)s),
                 l AS (SELECT l.qty FROM dw.fact_sales_line l JOIN f USING (source_system, source_trx_id))
            SELECT 'pendapatan kotor', (SELECT sum(gross_revenue) FROM mart.mv_daily_outlet_kpi), (SELECT sum(gross_amount) FROM f)
            UNION ALL SELECT 'jumlah transaksi', (SELECT sum(trx_count) FROM mart.mv_daily_outlet_kpi), (SELECT count(*) FROM f)
            UNION ALL SELECT 'pendapatan bersih', (SELECT sum(net_revenue) FROM mart.mv_revenue_by_channel), (SELECT sum(net_amount) FROM f)
            UNION ALL SELECT 'qty item', (SELECT sum(qty) FROM mart.mv_menu_engineering WHERE outlet_code = 'ALL'), (SELECT sum(qty) FROM l)
            UNION ALL SELECT 'jumlah ulasan', (SELECT sum(review_count) FROM mart.mv_customer_voice), (SELECT count(*) FROM dw.fact_review)
        """, {"c": cutoff}).fetchall()
        for name, mart_v, fact_v in recon:
            diff = (mart_v or 0) - (fact_v or 0)
            line(OK if diff == 0 else FAIL, f"rekonsiliasi {name}", f"mart {ribu(mart_v)} | fakta {ribu(fact_v)} | selisih {ribu(diff)}")
            if diff:
                failed.append(name)
        speed = conn.execute("SELECT count(*) FROM dw.fact_transaction WHERE NOT is_cancelled AND loaded_at > %s",
                             (cutoff,)).fetchone()[0]
        line(OK, "speed layer setelah refresh", f"{ribu(speed)} transaksi realtime (masuk mart pada batch berikutnya)")
        lag = conn.execute("SELECT outlet_code, max(full_date) FROM mart.mv_daily_outlet_kpi GROUP BY 1 ORDER BY 1").fetchall()
        latest = max(d for _, d in lag)
        behind = [f"{o} ({d:%d-%m})" for o, d in lag if d < latest]
        line(OK if not behind else WARN, "data terbaru per gerai",
             f"sampai {latest:%d-%m-%Y}" + (f"; tertinggal: {', '.join(behind)}" if behind else ""))
    if failed:
        print("== GAGAL: " + ", ".join(failed) + " ==")
        return 1
    print("== Data mart segar dan konsisten dengan tabel fakta ==")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("check", choices=["sources", "dq", "freshness"])
    ap.add_argument("--trigger", default=None, help="penanda pemicu (ETL_TRIGGER) run batch yang dicek")
    a = ap.parse_args()
    sys.exit({"sources": check_sources, "dq": lambda: check_dq(a.trigger),
              "freshness": lambda: check_freshness(a.trigger)}[a.check]())
