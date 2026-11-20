"""
Mengisi SISTEM SUMBER dengan data hasil generator:
  - S1: CSV di data/sources/pos/   -> PostgreSQL pos-db (database kopinusa_pos)
  - S4: data/sources/reviews/*.jsonl -> MongoDB (kopinusa_cx.reviews)
S2 (Excel) dan S3 (JSON) cukup berupa file di folder data/sources/.

Idempoten: kalau sumber sudah terisi, tidak diisi ulang.
Jalankan:  python -m generator.load_sources
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import psycopg
from pymongo import MongoClient

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "data" / "sources"

POS_DSN = os.getenv("POS_DSN", "postgresql://postgres:postgres@localhost:5433/kopinusa_pos")
MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017")

# Urutan penting karena foreign key
POS_TABLES = ["outlet", "product", "product_price_history", "member", "sales_transaction", "sales_item"]


def wait_for(fn, name, tries=30):
    for i in range(tries):
        try:
            return fn()
        except Exception as exc:  # layanan belum siap
            print(f"  menunggu {name} ... ({exc.__class__.__name__})")
            time.sleep(2)
    sys.exit(f"{name} tidak bisa dihubungi")


def load_pos():
    conn = wait_for(lambda: psycopg.connect(POS_DSN, autocommit=False), "pos-db")
    with conn, conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM pos.sales_transaction")
        if cur.fetchone()[0] > 0:
            print("S1 pos-db sudah terisi -> dilewati")
            return
        # Data historis: matikan trigger realtime agar tidak menghasilkan 160 rb event
        cur.execute("SET session_replication_role = replica")
        for t in POS_TABLES:
            path = SRC / "pos" / f"{t}.csv"
            header = path.open(encoding="utf-8").readline().strip()
            with path.open("rb") as f, cur.copy(f"COPY pos.{t} ({header}) FROM STDIN WITH (FORMAT csv, HEADER true)") as cp:
                while chunk := f.read(1 << 20):
                    cp.write(chunk)
            cur.execute(f"SELECT count(*) FROM pos.{t}")
            print(f"S1 pos.{t:<22} {cur.fetchone()[0]:>8} baris")
        cur.execute("SET session_replication_role = DEFAULT")


def load_reviews():
    client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=3000)
    wait_for(lambda: client.admin.command("ping"), "mongo")
    col = client["kopinusa_cx"]["reviews"]
    if col.estimated_document_count() > 0:
        print("S4 MongoDB reviews sudah terisi -> dilewati")
        return
    docs = [json.loads(line) for line in (SRC / "reviews" / "reviews.jsonl").open(encoding="utf-8")]
    col.insert_many(docs, ordered=True)
    col.create_index("created_at")
    print(f"S4 kopinusa_cx.reviews        {col.count_documents({}):>8} dokumen")


if __name__ == "__main__":
    load_pos()
    load_reviews()
    print("Sumber data siap.")
