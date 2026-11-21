"""Utilitas bersama pipeline: koneksi, Data Lake, COPY cepat, dan pencatatan lineage."""

from __future__ import annotations

import json
import os
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path

import pandas as pd
import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parent.parent
SOURCES = ROOT / "data" / "sources"
EXTERNAL = ROOT / "data" / "external"
LAKE = ROOT / "datalake"

DW_DSN = os.getenv("DW_DSN", "postgresql://postgres:kopinusa@localhost:5434/kopinusa_dw")
POS_DSN = os.getenv("POS_DSN", "postgresql://postgres:kopinusa@localhost:5433/kopinusa_pos")
MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017")
# Salt hashing nomor HP. Di produksi disimpan sebagai rahasia; nilai bawaan dipakai agar replikasi identik.
CUSTOMER_SALT = os.getenv("CUSTOMER_SALT", "kopinusa-2026")
# Password akun aplikasi dashboard (role kn_dashboard). Disimpan di .env, bukan di SQL/Git.
DASHBOARD_DB_PASSWORD = os.getenv("DASHBOARD_DB_PASSWORD", "kopinusa_dash")


def dw_connect(autocommit: bool = False) -> psycopg.Connection:
    return psycopg.connect(DW_DSN, autocommit=autocommit)


def migrate(conn: psycopg.Connection) -> None:
    """Menjalankan semua DDL di sql/dw secara berurutan (semuanya idempoten)."""
    for f in sorted((ROOT / "sql" / "dw").glob("*.sql")):
        conn.execute(f.read_text(encoding="utf-8"))
    # Rahasia tidak ditulis di berkas SQL: password dashboard diambil dari environment
    conn.execute(sql.SQL("ALTER ROLE kn_dashboard WITH LOGIN PASSWORD {}").format(sql.Literal(DASHBOARD_DB_PASSWORD)))
    conn.commit()


# --------------------------------------------------------------------------- Data Lake
def lake_path(layer: str, name: str, ingest: date | None = None, suffix: str = ".parquet") -> Path:
    """bronze/<sumber>/ingest_date=YYYY-MM-DD/<nama>  |  silver/<entitas>/<nama>"""
    base = LAKE / layer / name.split("/")[0]
    if ingest is not None:
        base = base / f"ingest_date={ingest.isoformat()}"
    base.mkdir(parents=True, exist_ok=True)
    return base / (name.split("/")[-1] + suffix)


def write_parquet(df: pd.DataFrame, layer: str, name: str, ingest: date | None = None) -> Path:
    p = lake_path(layer, name, ingest)
    df.to_parquet(p, index=False)
    return p


# --------------------------------------------------------------------------- COPY cepat
def copy_rows(cur: psycopg.Cursor, table: str, df: pd.DataFrame) -> int:
    cols = list(df.columns)
    # Ubah ke objek Python biasa; NaN/NaT/NA -> NULL
    obj = df.astype(object).where(df.notna(), None)
    with cur.copy(f"COPY {table} ({', '.join(cols)}) FROM STDIN") as cp:
        for row in obj.itertuples(index=False, name=None):
            cp.write_row(row)
    return len(df)


def upsert(cur: psycopg.Cursor, table: str, df: pd.DataFrame, key: list[str]) -> int:
    """Muat ke tabel sementara lalu INSERT ... ON CONFLICT DO UPDATE (idempoten)."""
    if df.empty:
        return 0
    tmp = "tmp_" + table.replace(".", "_")
    cur.execute(f"CREATE TEMP TABLE {tmp} (LIKE {table} INCLUDING DEFAULTS) ON COMMIT DROP")
    copy_rows(cur, tmp, df)
    cols = list(df.columns)
    updates = ", ".join(f"{c} = EXCLUDED.{c}" for c in cols if c not in key) or None
    conflict = f"ON CONFLICT ({', '.join(key)}) " + (f"DO UPDATE SET {updates}" if updates else "DO NOTHING")
    cur.execute(f"INSERT INTO {table} ({', '.join(cols)}) SELECT {', '.join(cols)} FROM {tmp} {conflict}")
    n = cur.rowcount
    cur.execute(f"DROP TABLE {tmp}")
    return n


# --------------------------------------------------------------------------- lineage
class RunLog:
    """Mencatat satu eksekusi pipeline ke gov.etl_run dan tiap langkah ke gov.etl_step_log."""

    def __init__(self, conn: psycopg.Connection, pipeline: str):
        self.conn = conn
        self.run_id = conn.execute("INSERT INTO gov.etl_run (pipeline) VALUES (%s) RETURNING run_id",
                                   (pipeline,)).fetchone()[0]
        conn.commit()

    @contextmanager
    def step(self, step: str, source: str = "", target: str = ""):
        info = {"rows_in": None, "rows_out": None, "rows_rejected": None, "note": None}
        start = datetime.now().astimezone()
        print(f"  ▶ {step:<34} {source} → {target}", flush=True)
        yield info
        self.conn.execute(
            "INSERT INTO gov.etl_step_log (run_id, step, source, target, rows_in, rows_out, rows_rejected,"
            " started_at, finished_at, note) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,clock_timestamp(),%s)",
            (self.run_id, step, source, target, info["rows_in"], info["rows_out"], info["rows_rejected"],
             start, info["note"]))
        self.conn.commit()
        print(f"    masuk={info['rows_in']} keluar={info['rows_out']} ditolak={info['rows_rejected']}", flush=True)

    def finish(self, status: str = "SUCCESS", note: str | None = None):
        self.conn.execute("UPDATE gov.etl_run SET finished_at = clock_timestamp(), status = %s, note = %s "
                          "WHERE run_id = %s", (status, note, self.run_id))
        self.conn.commit()


def _clean_json(v):
    """NaN/NaT tidak sah di JSON -> None."""
    if isinstance(v, dict):
        return {k: _clean_json(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_clean_json(x) for x in v]
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    return v


def quarantine(conn: psycopg.Connection, run_id: int, source: str, rows: list[dict]) -> int:
    """Baris yang gagal aturan kritis tidak dibuang: disimpan beserta alasannya."""
    if not rows:
        return 0
    with conn.cursor() as cur:
        df = pd.DataFrame([{"run_id": run_id, "source": source, "record_key": r["key"], "rule_id": r["rule"],
                            "reason": r["reason"], "payload": json.dumps(_clean_json(r.get("payload", {})), default=str)}
                           for r in rows])
        copy_rows(cur, "gov.quarantine_log", df)
    lake = pd.DataFrame(rows).assign(payload=lambda d: d["payload"].map(lambda x: json.dumps(_clean_json(x), default=str)))
    write_parquet(lake, "quarantine", f"{source.lower()}/rejected_run{run_id}")
    return len(rows)
