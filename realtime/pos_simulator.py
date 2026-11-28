"""
Simulator kasir: memasukkan transaksi BARU ke database POS (S1) secara terus-menerus,
seolah-olah 4 outlet modern sedang melayani pelanggan saat ini.

Setiap INSERT memicu trigger -> event_outbox + pg_notify -> rt-processor -> Data Warehouse.
Sekitar 3% transaksi sengaja dibuat rusak (qty 0) untuk mendemonstrasikan validasi realtime.

Jalankan:  python -m realtime.pos_simulator          (interval acak RT_MIN..RT_MAX detik)
           python -m realtime.pos_simulator --burst 500   (uji beban: 500 transaksi secepatnya)
"""

from __future__ import annotations

import argparse
import os
import random
import time
from datetime import datetime, timedelta, timezone

import psycopg

from generator import config as C

POS_DSN = os.getenv("POS_DSN", "postgresql://postgres:kopinusa@localhost:5433/kopinusa_pos")
RT_MIN = float(os.getenv("RT_MIN", "2"))
RT_MAX = float(os.getenv("RT_MAX", "6"))
BAD_RATE = float(os.getenv("RT_BAD_RATE", "0.03"))
WIB = timezone(timedelta(hours=7))

MODERN = [o for o in C.OUTLETS if o["pos"] == "modern"]
PRODUCTS = [(p[0], p[5], p[7]) for p in C.PRODUCTS]          # kode, harga terkini, bobot
WEIGHTS = [w for _, _, w in PRODUCTS]


def next_seq(cur, outlet: str, day: str, day_start: datetime) -> int:
    """Nomor urut berikutnya untuk outlet & hari ini. Dipanggil DI DALAM transaksi: advisory lock
    per outlet-hari membuat dua simulator yang berjalan bersamaan (mis. service pos-simulator +
    uji beban --burst) mengantre, sehingga tidak pernah membangkitkan trx_id yang sama."""
    prefix = f"TRX-{outlet}-{day}-L"
    cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (prefix,))
    # filter outlet + created_at memakai indeks idx_trx_outlet_time (hanya baris outlet itu sejak
    # awal hari ini), bukan memindai seluruh tabel; LIKE tetap menjamin hanya ID live hari ini.
    cur.execute("SELECT coalesce(max(substring(trx_id FROM '-L([0-9]+)$')::int), 0) + 1"
                " FROM pos.sales_transaction WHERE outlet_code = %s AND created_at >= %s AND trx_id LIKE %s",
                (outlet, day_start, prefix + "%"))
    return cur.fetchone()[0]


def open_outlets(now: datetime) -> list:
    """Outlet POS modern yang sedang buka. Outlet tutup tidak menghasilkan transaksi (realistis,
    dan sesuai aturan DQ V03 yang dipakai batch maupun rt-processor)."""
    return [o for o in MODERN if o["open"] <= now.hour < o["close"]]


def one_transaction(conn, rnd: random.Random, members: dict, outlets: list) -> str:
    o = rnd.choice(outlets)
    now = datetime.now(WIB)
    day = now.strftime("%Y%m%d")
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)   # 00.00 WIB hari ini
    with conn.cursor() as cur:
        picks = rnd.choices(PRODUCTS, weights=WEIGHTS, k=rnd.choice([1, 1, 2, 2, 3]))
        lines = {}
        for code, price, _ in picks:
            q = lines.get(code, (0, price))[0] + 1
            lines[code] = (q, price)
        bad = rnd.random() < BAD_RATE
        if bad:                                          # transaksi rusak: qty 0
            first = next(iter(lines))
            lines[first] = (0, lines[first][1])
        subtotal = sum(q * p for q, p in lines.values())
        member = rnd.choice(members[o["code"]]) if members[o["code"]] and rnd.random() < 0.3 else None
        discount = round(subtotal * 0.05) if member else 0
        wait = max(1.0, rnd.gauss(4.0, 1.2))
        with conn.transaction():                         # header + item = satu transaksi DB
            trx_id = f"TRX-{o['code']}-{day}-L{next_seq(cur, o['code'], day, day_start):05d}"
            cur.execute(
                "INSERT INTO pos.sales_transaction (trx_id, outlet_code, cashier_id, member_id, channel, payment_method,"
                " created_at, served_at, subtotal, discount_amount, total_amount, status, updated_at) VALUES "
                "(%s,%s,%s,%s,%s,%s, clock_timestamp(), clock_timestamp() + %s * interval '1 minute', %s,%s,%s,'PAID',"
                " clock_timestamp())",
                (trx_id, o["code"], f"K-{o['code']}-{rnd.randint(1, 3)}", member,
                 rnd.choice(["DINE_IN", "TAKEAWAY"]), rnd.choice(["QRIS", "QRIS", "Tunai", "Debit", "E-Wallet"]),
                 round(wait, 1), subtotal, discount, subtotal - discount))
            for i, (code, (q, p)) in enumerate(lines.items(), start=1):
                cur.execute("INSERT INTO pos.sales_item VALUES (%s,%s,%s,%s,%s,%s)", (trx_id, i, code, q, p, q * p))
    return trx_id + (" (RUSAK: qty 0)" if bad else "")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--burst", type=int, default=0, help="uji beban: kirim N transaksi tanpa jeda lalu berhenti")
    args = ap.parse_args()
    rnd = random.Random()            # sengaja TIDAK ber-seed: ini data live, bukan data historis
    for _ in range(30):
        try:
            conn = psycopg.connect(POS_DSN, autocommit=True)
            break
        except psycopg.OperationalError:
            print("menunggu pos-db ...")
            time.sleep(2)
    with conn.cursor() as cur:
        cur.execute("SELECT member_id, home_outlet FROM pos.member")
        members = {o["code"]: [] for o in MODERN}
        for mid, home in cur.fetchall():
            members.setdefault(home, []).append(mid)
    if args.burst:
        outlets = open_outlets(datetime.now(WIB))
        if not outlets:
            print(f"Semua outlet sedang tutup ({datetime.now(WIB):%H:%M} WIB). Uji beban hanya bisa saat jam buka "
                  "(07.00-23.00 WIB).")
            return
        t0 = time.perf_counter()
        for _ in range(args.burst):
            one_transaction(conn, rnd, members, outlets)
        dt = time.perf_counter() - t0
        print(f"BURST selesai: {args.burst} transaksi dalam {dt:.1f} detik ({args.burst / dt:.0f} transaksi/detik)")
        return
    print(f"Simulator kasir aktif: {len(MODERN)} outlet, jeda {RT_MIN}-{RT_MAX} detik, {BAD_RATE:.0%} rusak")
    closed_logged = False
    while True:
        outlets = open_outlets(datetime.now(WIB))
        if not outlets:
            if not closed_logged:
                print(f"{datetime.now(WIB):%H:%M:%S}  semua outlet tutup - simulator menunggu jam buka", flush=True)
                closed_logged = True
            time.sleep(60)
            continue
        closed_logged = False
        print(f"{datetime.now(WIB):%H:%M:%S}  INSERT {one_transaction(conn, rnd, members, outlets)}", flush=True)
        time.sleep(rnd.uniform(RT_MIN, RT_MAX))


if __name__ == "__main__":
    main()
