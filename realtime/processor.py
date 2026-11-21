"""
Stream processor (speed layer): LISTEN 'kopinusa_sales' di POS -> validasi -> Data Warehouse.

Alur per event:
  1. terima notifikasi (payload: event_id, trx_id, outlet, total, created_at)
  2. ambil header + item transaksi dari POS
  3. validasi DQ realtime — aturan SAMA dengan batch: qty 1..50 (V01), waktu dalam jam buka outlet &
     tidak di masa depan (V03), produk dikenal -> tidak valid: REJECTED + alert + karantina
  4. petakan ke kunci dimensi (outlet, kanal, bayar, produk versi harga yang berlaku, pelanggan)
  5. UPSERT ke dw.fact_transaction & dw.fact_sales_line (load_path='realtime')
  6. catat latensi di rt.event_log, tandai outbox processed_at
Saat menyala, processor lebih dulu memproses event outbox yang belum diproses (catch-up),
sehingga tidak ada event hilang meskipun processor sempat mati.

Jalankan:  python -m realtime.processor
"""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import psycopg

from pipeline import mdm

POS_DSN = os.getenv("POS_DSN", "postgresql://postgres:kopinusa@localhost:5433/kopinusa_pos")
DW_DSN = os.getenv("DW_DSN", "postgresql://postgres:kopinusa@localhost:5434/kopinusa_dw")
CHANNEL = "kopinusa_sales"
LATENCY_ALERT_MS = 1000


def connect(dsn, name, autocommit=True):
    for _ in range(60):
        try:
            return psycopg.connect(dsn, autocommit=autocommit)
        except psycopg.OperationalError:
            print(f"menunggu {name} ...", flush=True)
            time.sleep(2)
    raise SystemExit(f"{name} tidak bisa dihubungi")


class KeyCache:
    """Kunci dimensi disimpan di memori agar setiap event cukup 1 kali tulis ke DW."""

    def __init__(self, dw):
        q = lambda s: dw.execute(s).fetchall()
        self.outlet = dict(q("SELECT outlet_code, outlet_key FROM dw.dim_outlet"))
        self.hours = {c: (o, h) for c, o, h in q("SELECT outlet_code, open_hour, close_hour FROM dw.dim_outlet")}
        self.channel = dict(q("SELECT channel_code, channel_key FROM dw.dim_channel"))
        self.payment = dict(q("SELECT method, payment_key FROM dw.dim_payment"))
        self.product = {}
        for code, key, vf, vt in q("SELECT product_code, product_key, valid_from, valid_to FROM dw.dim_product"):
            self.product.setdefault(code, []).append((vf, vt, key))
        self.customer = dict(q("SELECT customer_hash, customer_key FROM dw.dim_customer"))

    def product_key(self, code, d):
        for vf, vt, key in self.product.get(code, []):
            if vf <= d <= vt:
                return key
        return None


def process(pos, dw, cache, ev: dict, via: str, received: datetime) -> str:
    trx_id = ev["trx_id"]
    hdr = pos.execute("SELECT t.outlet_code, t.channel, t.payment_method, t.created_at, t.served_at, t.discount_amount,"
                      " m.phone FROM pos.sales_transaction t LEFT JOIN pos.member m USING (member_id)"
                      " WHERE t.trx_id = %s", (trx_id,)).fetchone()
    items = pos.execute("SELECT line_no, product_code, qty, unit_price FROM pos.sales_item WHERE trx_id = %s"
                        " ORDER BY line_no", (trx_id,)).fetchall()
    outlet, channel, pay, created, served, discount, phone = hdr
    wib = created.astimezone(ZoneInfo("Asia/Jakarta"))
    d = wib.date()

    # ---- validasi DQ realtime
    errors = [f"baris {ln}: qty {q} tidak valid" for ln, _, q, _ in items if not 1 <= q <= 50]
    open_h, close_h = cache.hours[outlet]
    time_bad = not open_h <= wib.hour < close_h or created > datetime.now(timezone.utc)
    if time_bad:                                          # V03: sama persis dengan aturan batch
        errors.insert(0, f"waktu {wib:%H:%M} WIB di luar jam buka {open_h:02d}-{close_h:02d} atau di masa depan")
    errors += [f"baris {ln}: produk {c} tidak dikenal" for ln, c, _, _ in items if cache.product_key(c, d) is None]
    if not items:
        errors.append("transaksi tanpa item")
    status = "REJECTED" if errors else "LOADED"

    with dw.transaction():
        if errors:
            msg = "; ".join(errors)
            dw.execute("INSERT INTO rt.alert (outlet_code, alert_type, severity, message) VALUES (%s,%s,%s,%s)",
                       (outlet, "TRANSAKSI_TIDAK_VALID", "WARNING", f"{trx_id}: {msg}"))
            dw.execute("INSERT INTO gov.quarantine_log (run_id, source, record_key, rule_id, reason, payload) VALUES"
                       " (NULL, 'RT', %s, %s, %s, %s)", (trx_id, "V03" if time_bad else "V01", msg,
                                                     json.dumps({"event_id": ev["event_id"]})))
        else:
            e164 = mdm.normalize_phone(phone)
            ckey = cache.customer.get(mdm.customer_hash(e164)) if e164 else None
            gross = sum(q * p for _, _, q, p in items)
            key = (d.year * 10000 + d.month * 100 + d.day, wib.hour, cache.outlet[outlet])
            dw.execute(
                "INSERT INTO dw.fact_transaction (source_system, source_trx_id, date_key, hour_key, outlet_key,"
                " channel_key, payment_key, customer_key, weather_hour_key, trx_ts, items_count, gross_amount,"
                " discount_amount, commission_amount, net_amount, wait_minutes, is_cancelled, load_path)"
                " VALUES ('POS',%s,%s,%s,%s,%s,%s,%s,NULL,%s,%s,%s,%s,0,%s,%s,false,'realtime')"
                " ON CONFLICT (source_system, source_trx_id) DO NOTHING",
                (trx_id, *key, cache.channel[channel], cache.payment.get(pay or "Tidak diketahui", 9), ckey, created,
                 sum(q for _, _, q, _ in items), gross, discount, gross - discount,
                 round((served - created).total_seconds() / 60, 1) if served else None))
            with dw.cursor() as cur:
                cur.executemany(
                    "INSERT INTO dw.fact_sales_line (source_system, source_trx_id, line_no, date_key, hour_key,"
                    " outlet_key, product_key, channel_key, customer_key, qty, unit_price, gross_amount, is_cancelled,"
                    " load_path) VALUES ('POS',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,false,'realtime')"
                    " ON CONFLICT DO NOTHING",
                    [(trx_id, ln, *key, cache.product_key(c, d), cache.channel[channel], ckey, q, p, q * p)
                     for ln, c, q, p in items])
        loaded = datetime.now(timezone.utc)
        lat = (received - created).total_seconds() * 1000
        e2e = (loaded - created).total_seconds() * 1000
        dw.execute("INSERT INTO rt.event_log VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                   (ev["event_id"], trx_id, outlet, created, received, loaded, round(lat, 2), round(e2e, 2), via,
                    status, "; ".join(errors) or None))
        if via == "notify" and lat > LATENCY_ALERT_MS:
            dw.execute("INSERT INTO rt.alert (outlet_code, alert_type, severity, message) VALUES (%s,%s,%s,%s)",
                       (outlet, "LATENSI_TINGGI", "INFO", f"{trx_id}: latensi {lat:.0f} ms"))
    pos.execute("UPDATE pos.event_outbox SET processed_at = clock_timestamp() WHERE event_id = %s", (ev["event_id"],))
    return f"{status:<8} {trx_id:<32} latensi={lat:7.2f} ms  e2e={e2e:7.2f} ms  ({via})"


def catch_up(pos, dw, cache) -> int:
    rows = pos.execute("SELECT event_id, trx_id FROM pos.event_outbox WHERE processed_at IS NULL ORDER BY event_id"
                       ).fetchall()
    for eid, trx in rows:
        print("  " + process(pos, dw, cache, {"event_id": eid, "trx_id": trx}, "catch-up",
                             datetime.now(timezone.utc)), flush=True)
    return len(rows)


def main():
    pos = connect(POS_DSN, "pos-db")
    dw = connect(DW_DSN, "dw-db")
    listener = connect(POS_DSN, "pos-db (listener)")
    cache = KeyCache(dw)
    listener.execute(f"LISTEN {CHANNEL}")            # dengarkan DULU, baru catch-up -> tak ada celah
    n = catch_up(pos, dw, cache)
    print(f"rt-processor aktif: LISTEN {CHANNEL} | catch-up outbox: {n} event", flush=True)
    while True:
        for note in listener.notifies(timeout=5.0):
            received = datetime.now(timezone.utc)
            ev = json.loads(note.payload)
            try:
                print("  " + process(pos, dw, cache, ev, "notify", received), flush=True)
            except Exception as exc:              # satu event gagal tidak boleh mematikan processor
                print(f"  ERROR {ev.get('trx_id')}: {exc}", flush=True)
        # setelah setiap jeda, pastikan tidak ada event yang terlewat
        catch_up(pos, dw, cache)


if __name__ == "__main__":
    main()
