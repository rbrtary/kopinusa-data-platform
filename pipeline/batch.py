"""
Pipeline BATCH KopiNusa:  Extract -> DQ (raw) -> Transform + MDM + NLP -> DQ (clean) + gate -> Load

Jalankan:
    python -m pipeline.batch            # inkremental (hanya data/file baru)
    python -m pipeline.batch --full     # proses ulang semua sumber dari awal

Setiap langkah tercatat di gov.etl_step_log (lineage), setiap aturan DQ di gov.dq_result,
baris yang ditolak di gov.quarantine_log + datalake/quarantine/.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import warnings
import json
import re
import shutil
import sys
from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd
import psycopg
from pymongo import MongoClient

from pipeline import mdm, nlp
from pipeline.common import (EXTERNAL, LAKE, MONGO_URI, POS_DSN, SOURCES, RunLog, copy_rows, dw_connect,
                             migrate, quarantine, upsert, write_parquet)
from pipeline.quality import DQRecorder

# pandas.read_sql dengan koneksi psycopg berfungsi baik; peringatan "gunakan SQLAlchemy" disembunyikan
warnings.filterwarnings("ignore", message="pandas only supports SQLAlchemy")
WIB = "Asia/Jakarta"
# Siapa yang memicu run ini (lineage). Airflow mengisinya dengan run_id DAG; tanpa itu = manual.
TRIGGER = os.getenv("ETL_TRIGGER", "manual")
CHANNELS = [(1, "DINE_IN", "Makan di tempat", "Offline", 0), (2, "TAKEAWAY", "Bawa pulang", "Offline", 0),
            (3, "WALK_IN", "Offline (kasir lama, tak terinci)", "Offline", 0),
            (4, "GOFOOD", "GoFood", "Delivery", 0.20), (5, "GRABFOOD", "GrabFood", "Delivery", 0.20)]
PAYMENTS = {"QRIS": 1, "Tunai": 2, "Debit": 3, "E-Wallet": 4, "Platform": 5, "Tidak diketahui": 9}
PLATFORMS = {"Google Maps": 1, "GoFood": 2, "GrabFood": 3}
HARI = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]
BULAN = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus", "September",
         "Oktober", "November", "Desember"]


def sha256_file(p) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def to_int_rupiah(v):
    """'Rp 25.000' / '25.000' / 25000 -> 25000"""
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return None
    if isinstance(v, (int, np.integer, float)):
        return int(v)
    d = re.sub(r"[^\d]", "", str(v))
    return int(d) if d else None


# =========================================================================== REFERENSI / MASTER
def load_reference(conn, log):
    with log.step("ref_master_data", "S1 pos.outlet/product + CSV referensi", "ref.*") as st:
        with psycopg.connect(POS_DSN) as pos:
            outlets = pd.read_sql("SELECT * FROM pos.outlet ORDER BY outlet_code", pos)
            products = pd.read_sql("SELECT * FROM pos.product ORDER BY product_code", pos)
            prices = pd.read_sql("SELECT * FROM pos.product_price_history ORDER BY product_code, valid_from", pos)
        products["is_signature"] = products.product_code.isin(["KN-C07", "KN-C08"])
        hol = pd.read_csv(EXTERNAL / "reference" / "libur_nasional_2026.csv")
        cur_alias = pd.read_csv(EXTERNAL / "reference" / "product_alias_curated.csv")
        out_alias = pd.read_csv(EXTERNAL / "reference" / "outlet_alias_curated.csv")
        with conn.cursor() as cur:
            upsert(cur, "ref.outlet_master", outlets[["outlet_code", "outlet_name", "city", "area_type",
                                                     "pos_system", "open_hour", "close_hour"]], ["outlet_code"])
            upsert(cur, "ref.product_master", products[["product_code", "product_name", "category",
                                                       "temperature", "is_signature"]], ["product_code"])
            upsert(cur, "ref.product_price", prices[["product_code", "price", "valid_from", "valid_to"]],
                   ["product_code", "valid_from"])
            upsert(cur, "ref.holiday", hol.rename(columns={})[["tanggal", "nama", "jenis"]], ["tanggal"])
            ca = pd.DataFrame({"alias_norm": cur_alias.alias.map(mdm.norm_text), "product_code": cur_alias.product_code,
                               "source": "steward", "match_method": "curated", "confidence": 100.0,
                               "approved_by": cur_alias.approved_by})
            upsert(cur, "ref.product_alias", ca, ["alias_norm"])
            oa = pd.DataFrame({"alias_norm": out_alias.alias.map(mdm.OutletMatcher._clean),
                               "outlet_code": out_alias.outlet_code, "match_method": "curated", "confidence": 100.0})
            upsert(cur, "ref.outlet_alias", oa, ["alias_norm"])
        conn.commit()
        st.update(rows_in=len(outlets) + len(products) + len(prices) + len(hol) + len(ca),
                  rows_out=len(outlets) + len(products) + len(prices) + len(hol) + len(ca), rows_rejected=0)
    curated = dict(pd.read_sql("SELECT alias_norm, product_code FROM ref.product_alias", conn).values)
    ocurated = dict(pd.read_sql("SELECT alias_norm, outlet_code FROM ref.outlet_alias", conn).values)
    return outlets, products, prices, curated, ocurated


def price_lookup(prices: pd.DataFrame):
    p = prices.copy()
    p["valid_from"] = pd.to_datetime(p.valid_from)
    p["valid_to"] = pd.to_datetime(p.valid_to).fillna(pd.Timestamp("2099-12-31"))
    return p


def attach_master_price(df: pd.DataFrame, prices: pd.DataFrame, date_col="date") -> pd.Series:
    m = df[["product_code", date_col]].reset_index().merge(prices, on="product_code", how="left")
    d = pd.to_datetime(m[date_col])
    m = m[(d >= m.valid_from) & (d <= m.valid_to)]
    return m.set_index("index")["price"].reindex(df.index)


# =========================================================================== S1 POS
WATERMARK_LOOKBACK = timedelta(minutes=10)


def extract_pos(conn, log, ingest, full):
    # Batas ekstraksi inkremental = watermark - 10 menit (lookback): transaksi yang di-commit sedikit
    # terlambat tetap terambil; baris yang terbaca ulang aman karena pemuatan memakai upsert.
    # least(..., updated_at): bila watermark tersimpan terlanjur di masa depan (data kotor), batasnya
    # kembali ke waktu batch terakhir dijalankan sehingga tidak ada transaksi yang terlewat.
    wm = None if full else conn.execute("SELECT least(last_value::timestamptz, updated_at) FROM gov.etl_watermark "
                                        "WHERE source='S1'").fetchone()
    since = wm[0] - WATERMARK_LOOKBACK if wm else "1900-01-01"
    with log.step("extract_S1_pos", "pos-db kopinusa_pos", "bronze/pos") as st:
        with psycopg.connect(POS_DSN) as pos:
            trx = pd.read_sql("SELECT * FROM pos.sales_transaction WHERE updated_at > %(s)s ORDER BY trx_id",
                              pos, params={"s": since})
            items = pd.read_sql("SELECT i.* FROM pos.sales_item i JOIN pos.sales_transaction t USING (trx_id) "
                                "WHERE t.updated_at > %(s)s ORDER BY i.trx_id, i.line_no", pos, params={"s": since})
            members = pd.read_sql("SELECT * FROM pos.member ORDER BY member_id", pos)
        for name, df in (("sales_transaction", trx), ("sales_item", items), ("member", members)):
            write_parquet(df, "bronze", f"pos/{name}", ingest)
        st.update(rows_in=len(trx), rows_out=len(trx), rows_rejected=0, note=f"watermark > {since}")
    return trx, items, members


def transform_pos(trx, items, outlets, prices, dq, qrows):
    if trx.empty:
        return pd.DataFrame(), pd.DataFrame()
    trx = trx.copy()
    for c in ("created_at", "served_at", "updated_at"):
        trx[c] = pd.to_datetime(trx[c], utc=True).dt.tz_convert(WIB)
    items = items.merge(trx[["trx_id", "created_at"]], on="trx_id")
    items["date"] = items.created_at.dt.tz_localize(None).dt.normalize()
    items["master_price"] = attach_master_price(items, prices)

    # U01: duplikat akibat retry = outlet, kasir, member, kanal, metode bayar & isi belanja sama dalam 60 detik
    sig = (items.sort_values(["trx_id", "product_code"]).assign(s=lambda d: d.product_code + "x" + d.qty.astype(str))
           .groupby("trx_id").s.agg("|".join))
    trx["sig"] = (trx.trx_id.map(sig) + "#" + trx.total_amount.astype(str) + "#" + trx.member_id.fillna("-") + "#"
                  + trx.channel.fillna("-") + "#" + trx.payment_method.fillna("-"))
    trx = trx.sort_values(["outlet_code", "cashier_id", "sig", "created_at"]).reset_index(drop=True)
    gap = trx.groupby(["outlet_code", "cashier_id", "sig"]).created_at.diff().dt.total_seconds()
    trx["is_dup"] = gap.le(60).fillna(False)

    now = pd.Timestamp.now(tz=WIB)
    oh = outlets.set_index("outlet_code")
    hour = trx.created_at.dt.hour
    in_hours = (hour >= trx.outlet_code.map(oh.open_hour)) & (hour < trx.outlet_code.map(oh.close_hour))
    bad_time = ~in_hours | (trx.created_at > now)
    bad_qty_trx = set(items.loc[(items.qty <= 0) | (items.qty > 50), "trx_id"])

    # ---- DQ raw
    dq.record("C01", "S1", "raw", len(trx), trx.payment_method.notna().sum())
    dq.record("V01", "S1", "raw", len(items), items.qty.between(1, 50).sum())
    dq.record("V03", "S1", "raw", len(trx), (~bad_time).sum())
    dq.record("U01", "S1", "raw", len(trx), (~trx.is_dup).sum())
    dq.record("A01", "S1", "raw", len(items), (items.unit_price == items.master_price).sum())

    # ---- Transform
    reject = bad_time | trx.trx_id.isin(bad_qty_trx)
    for r in trx[reject & ~trx.is_dup].itertuples():
        reason = "waktu transaksi di luar jam buka/masa depan" if bad_time[r.Index] else "qty tidak valid (<=0 atau >50)"
        qrows.append(dict(key=r.trx_id, rule="V03" if bad_time[r.Index] else "V01", reason=reason,
                          payload={"created_at": r.created_at, "outlet": r.outlet_code, "total": r.total_amount}))
    clean = trx[~reject & ~trx.is_dup].copy()
    clean["payment_method"] = clean.payment_method.fillna("Tidak diketahui")
    clean["wait_minutes"] = ((clean.served_at - clean.created_at).dt.total_seconds() / 60).round(1)
    lines = items[items.trx_id.isin(clean.trx_id)].copy()

    # ---- DQ clean
    dq.record("C01", "S1", "clean", len(clean), (clean.payment_method != "").sum())
    dq.record("V01", "S1", "clean", len(lines), lines.qty.between(1, 50).sum())
    dq.record("V03", "S1", "clean", len(clean), len(clean))
    dq.record("U01", "S1", "clean", len(clean), len(clean) - clean.duplicated(["outlet_code", "cashier_id", "sig",
                                                                                 "created_at"]).sum())
    dq.record("A01", "S1", "clean", len(lines), (lines.unit_price == lines.master_price).sum())
    tx = pd.DataFrame({
        "source_system": "POS", "source_trx_id": clean.trx_id, "outlet_code": clean.outlet_code,
        "channel_code": clean.channel, "payment": clean.payment_method, "member_id": clean.member_id,
        "phone": None, "trx_ts": clean.created_at, "discount_amount": clean.discount_amount,
        "wait_minutes": clean.wait_minutes, "is_cancelled": False})
    ln = pd.DataFrame({"source_system": "POS", "source_trx_id": lines.trx_id, "line_no": lines.line_no,
                       "product_code": lines.product_code, "qty": lines.qty, "unit_price": lines.unit_price})
    return tx, ln


# =========================================================================== S2 EXCEL
SLO02_MAP = {"Tgl": "tgl", "Jam": "jam", "No Nota": "nota", "Nama Menu": "item", "Qty": "qty", "Harga": "price",
             "Total": "total", "Bayar": "payment", "No HP Member": "phone"}
YGY01_MAP = {"Tanggal Transaksi": "ts_text", "Invoice": "nota", "Item": "item", "Jumlah": "qty",
             "Harga Satuan (Rp)": "price", "Subtotal": "total", "Metode": "payment", "Member": "phone"}


def new_files(conn, pattern, full):
    files = sorted((SOURCES).glob(pattern))
    done = set() if full else {r[0] for r in conn.execute("SELECT file_path FROM gov.etl_file_log")}
    return [f for f in files if str(f.relative_to(SOURCES)) not in done]


def mark_files(conn, files, run_id, rows):
    for f in files:
        conn.execute("INSERT INTO gov.etl_file_log (file_path, sha256, rows_read, processed_run) VALUES (%s,%s,%s,%s)"
                     " ON CONFLICT (file_path) DO UPDATE SET sha256=EXCLUDED.sha256, rows_read=EXCLUDED.rows_read,"
                     " processed_run=EXCLUDED.processed_run, processed_at=clock_timestamp()",
                     (str(f.relative_to(SOURCES)), sha256_file(f), rows.get(f, 0), run_id))


def extract_excel(conn, log, ingest, full):
    files = new_files(conn, "legacy_pos_exports/*/*.xlsx", full)
    frames, rowcount = [], {}
    with log.step("extract_S2_excel", "data/sources/legacy_pos_exports", "bronze/legacy_excel") as st:
        for f in files:
            outlet = f.parent.name
            dest = LAKE / "bronze" / "legacy_excel" / f"ingest_date={ingest}" / f.name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, dest)                              # Bronze: file apa adanya
            raw = pd.read_excel(f, dtype=object)
            raw = raw.rename(columns=SLO02_MAP if outlet == "SLO02" else YGY01_MAP)
            raw["outlet_code"], raw["source_file"] = outlet, f.name
            frames.append(raw)
            rowcount[f] = len(raw)
        df = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
        st.update(rows_in=len(df), rows_out=len(df), rows_rejected=0, note=f"{len(files)} file baru")
    return df, files, rowcount


def parse_excel_ts(r):
    if r.outlet_code == "SLO02":
        if pd.isna(r.tgl):
            return pd.NaT
        return pd.to_datetime(f"{r.tgl} {str(r.jam).replace('.', ':')}", format="%d/%m/%Y %H:%M", errors="coerce")
    t = str(r.ts_text) if pd.notna(r.ts_text) else ""
    fmt = "%Y-%m-%d %H:%M" if re.match(r"\d{4}-", t) else "%d/%m/%Y %H:%M"
    return pd.to_datetime(t, format=fmt, errors="coerce")


def transform_excel(df, outlets, prices, matcher, dq, qrows):
    if df.empty:
        return pd.DataFrame(), pd.DataFrame(), pd.DataFrame(), {}
    for c in ("tgl", "jam", "ts_text"):
        if c not in df:
            df[c] = None
    blank = df[["item", "nota"]].isna().all(axis=1)
    summary = df.apply(lambda r: "TOTAL" in [str(v).strip().upper() for v in r.values], axis=1)
    data = df[~blank & ~summary].copy()
    data["ts"] = data.apply(parse_excel_ts, axis=1).dt.tz_localize(WIB)
    data["qty_n"] = pd.to_numeric(data.qty, errors="coerce")
    data["price_n"] = data.price.map(to_int_rupiah)
    data["total_n"] = data.total.map(to_int_rupiah)
    data["date"] = data.ts.dt.tz_localize(None).dt.normalize()
    data["item_clean"] = data["item"].astype(str).str.strip()
    res = data.item_clean.map(matcher.match)
    data["product_code"] = res.map(lambda x: x[0])
    data["match_method"] = res.map(lambda x: x[1])
    data["master_price"] = attach_master_price(data.assign(product_code=data.product_code.fillna("-")), prices)
    oh = outlets.set_index("outlet_code")
    hr = data.ts.dt.hour
    in_hours = (hr >= data.outlet_code.map(oh.open_hour)) & (hr < data.outlet_code.map(oh.close_hour))
    dup = data.duplicated(["outlet_code", "nota", "item_clean", "qty_n", "price_n", "total_n", "ts"])
    required = data[["ts", "item", "qty_n", "price_n"]].notna().all(axis=1)
    canonical = set(matcher.keys.values())

    # ---- DQ raw
    dq.record("C02", "S2", "raw", len(data), required.sum())
    dq.record("V01", "S2", "raw", len(data), data.qty_n.between(1, 50).sum())
    dq.record("V03", "S2", "raw", len(data), in_hours.sum())
    dq.record("U01", "S2", "raw", len(data), (~dup).sum())
    dq.record("K01", "S2", "raw", required.sum(), (data.total_n == data.qty_n * data.price_n)[required].sum())
    dq.record("K02", "S2", "raw", len(data), data.item_clean.map(mdm.norm_text).isin(canonical).sum())
    dq.record("A01", "S2", "raw", len(data), (data.price_n == data.master_price).sum())

    # ---- Transform
    bad = ~required | ~data.qty_n.between(1, 50) | ~in_hours | data.product_code.isna()
    for r in data[bad & ~dup].itertuples():
        rule = "C02" if pd.isna(r.qty_n) or pd.isna(r.ts) else ("K02" if pd.isna(r.product_code) else "V01")
        qrows.append(dict(key=f"{r.outlet_code}/{r.nota}", rule=rule,
                          reason={"C02": "kolom wajib kosong", "K02": "nama menu tidak terpetakan",
                                  "V01": "qty/jam tidak valid"}[rule],
                          payload={"file": r.source_file, "item": r.item, "qty": r.qty}))
    clean = data[~bad & ~dup].copy()
    clean["line_total"] = (clean.qty_n * clean.price_n).astype(int)   # K01: hitung ulang
    clean["payment"] = clean.payment.where(clean.payment.notna() & (clean.payment.astype(str).str.strip() != ""),
                                           "Tidak diketahui")
    clean["line_no"] = clean.groupby(["outlet_code", "nota"]).cumcount() + 1

    # ---- DQ clean
    dq.record("C02", "S2", "clean", len(clean), len(clean))
    dq.record("V01", "S2", "clean", len(clean), clean.qty_n.between(1, 50).sum())
    dq.record("V03", "S2", "clean", len(clean), len(clean))
    dq.record("U01", "S2", "clean", len(clean), len(clean))
    dq.record("K01", "S2", "clean", len(clean), (clean.line_total == clean.qty_n * clean.price_n).sum())
    dq.record("K02", "S2", "clean", int((~dup).sum()), int(data[~dup].product_code.notna().sum()))
    dq.record("A01", "S2", "clean", len(clean), (clean.price_n == clean.master_price).sum())

    hdr = clean.groupby(["outlet_code", "nota"], as_index=False).agg(
        trx_ts=("ts", "min"), payment=("payment", "first"), phone=("phone", "first"))
    tx = pd.DataFrame({"source_system": "EXCEL", "source_trx_id": hdr.nota, "outlet_code": hdr.outlet_code,
                       "channel_code": "WALK_IN", "payment": hdr.payment, "member_id": None, "phone": hdr.phone,
                       "trx_ts": hdr.trx_ts, "discount_amount": 0, "wait_minutes": np.nan, "is_cancelled": False})
    ln = pd.DataFrame({"source_system": "EXCEL", "source_trx_id": clean.nota, "line_no": clean.line_no,
                       "product_code": clean.product_code, "qty": clean.qty_n.astype(int),
                       "unit_price": clean.price_n.astype(int)})
    stats = {"blank_rows": int(blank.sum()), "summary_rows": int(summary.sum()), "dup_lines": int(dup.sum())}
    return tx, ln, data[["outlet_code", "phone"]], stats


# =========================================================================== S3 DELIVERY JSON
def extract_delivery(conn, log, ingest, full):
    files = new_files(conn, "delivery_exports/*/*.json", full)
    gof, grb, rowcount = [], [], {}
    with log.step("extract_S3_delivery", "data/sources/delivery_exports", "bronze/delivery") as st:
        for f in files:
            dest = LAKE / "bronze" / "delivery" / f"ingest_date={ingest}" / f.name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, dest)
            doc = json.loads(f.read_text(encoding="utf-8"))
            recs = doc.get("orders") or doc.get("data") or []
            for r in recs:
                r["_file"] = f.name
            (gof if "orders" in doc else grb).extend(recs)
            rowcount[f] = len(recs)
        st.update(rows_in=len(gof) + len(grb), rows_out=len(gof) + len(grb), rows_rejected=0,
                  note=f"{len(files)} file baru")
    return gof, grb, files, rowcount


def transform_delivery(gof, grb, outlets, matcher, omatcher, dq, qrows):
    rows, lines = [], []
    in_wib, mapped_outlet = 0, 0
    for r in gof:
        ts = pd.Timestamp(r["created_at"])                 # ...Z = UTC
        rows.append(dict(platform="GOFOOD", order_id=r["order_id"], outlet_code=r["merchant"]["id"].replace("KN-", ""),
                         ts=ts.tz_convert(WIB), was_utc=True, status=r["status"], subtotal=r["subtotal"],
                         items=[(i["name"], int(i["quantity"]), int(i["price"])) for i in r["items"]], file=r["_file"]))
    for r in grb:
        code, method, _ = omatcher.match(r["storeName"])
        rows.append(dict(platform="GRABFOOD", order_id=r["orderID"], outlet_code=code,
                         ts=pd.to_datetime(r["orderTime"], format="%d/%m/%Y %H:%M").tz_localize(WIB), was_utc=False,
                         status=r["orderState"], subtotal=to_int_rupiah(r["totalPrice"]),
                         items=[(i["itemName"], int(i["quantity"]), to_int_rupiah(i["unitPrice"])) for i in r["itemList"]],
                         file=r["_file"]))
    if not rows:
        return pd.DataFrame(), pd.DataFrame()
    od = pd.DataFrame(rows)
    od["dup"] = od.duplicated(["platform", "order_id"])
    od["calc"] = od["items"].map(lambda it: sum(q * p for _, q, p in it))
    il = od.explode("items").dropna(subset=["items"])
    il[["item_raw", "qty", "price"]] = pd.DataFrame(il["items"].tolist(), index=il.index)
    il["product_code"] = il.item_raw.map(lambda s: matcher.match(s)[0])
    canonical = set(matcher.keys.values())
    in_wib = (~od.was_utc).sum()
    mapped_outlet = od.outlet_code.notna().sum()

    # ---- DQ raw
    dq.record("U02", "S3", "raw", len(od), (~od.dup).sum())
    dq.record("K04", "S3", "raw", len(od), in_wib)
    dq.record("K03", "S3", "raw", len(od), mapped_outlet)
    dq.record("A02", "S3", "raw", len(od), (od.subtotal == od.calc).sum())
    dq.record("V01", "S3", "raw", len(il), il.qty.between(1, 50).sum())
    dq.record("K02", "S3", "raw", len(il), il.item_raw.map(mdm.norm_text).isin(canonical).sum())

    # ---- Transform
    od = od[~od.dup].copy()
    bad_orders = set(il.loc[il.product_code.isna() | ~il.qty.between(1, 50), "order_id"]) | \
        set(od.loc[od.outlet_code.isna(), "order_id"])
    for r in od[od.order_id.isin(bad_orders)].itertuples():
        qrows.append(dict(key=r.order_id, rule="K02", reason="item/outlet tidak terpetakan atau qty tidak valid",
                          payload={"file": r.file, "items": r.items}))
    od = od[~od.order_id.isin(bad_orders)]
    il = il[il.order_id.isin(od.order_id)].drop_duplicates(["platform", "order_id", "item_raw", "qty", "price"])
    il["line_no"] = il.groupby(["platform", "order_id"]).cumcount() + 1

    # ---- DQ clean
    dq.record("U02", "S3", "clean", len(od), len(od) - od.duplicated(["platform", "order_id"]).sum())
    dq.record("K04", "S3", "clean", len(od), len(od))
    dq.record("K03", "S3", "clean", len(od), od.outlet_code.notna().sum())
    dq.record("A02", "S3", "clean", len(od), len(od))       # subtotal dihitung ulang dari item
    dq.record("V01", "S3", "clean", len(il), il.qty.between(1, 50).sum())
    dq.record("K02", "S3", "clean", len(il), il.product_code.notna().sum())

    tx = pd.DataFrame({"source_system": od.platform, "source_trx_id": od.order_id, "outlet_code": od.outlet_code,
                       "channel_code": od.platform, "payment": "Platform", "member_id": None, "phone": None,
                       "trx_ts": od.ts, "discount_amount": 0, "wait_minutes": np.nan,
                       "is_cancelled": od.status.eq("CANCELLED")})
    ln = pd.DataFrame({"source_system": il.platform, "source_trx_id": il.order_id, "line_no": il.line_no,
                       "product_code": il.product_code, "qty": il.qty.astype(int), "unit_price": il.price.astype(int)})
    return tx, ln


# =========================================================================== S4 REVIEWS (MongoDB)
def extract_reviews(conn, log, ingest, full):
    wm = None if full else conn.execute("SELECT last_value FROM gov.etl_watermark WHERE source='S4'").fetchone()
    with log.step("extract_S4_reviews", "mongo kopinusa_cx.reviews", "bronze/reviews") as st:
        col = MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000)["kopinusa_cx"]["reviews"]
        q = {} if not wm else {"_id": {"$gt": __import__("bson").ObjectId(wm[0])}}
        docs = list(col.find(q).sort("_id", 1))
        last_id = str(docs[-1]["_id"]) if docs else (wm[0] if wm else None)
        for d in docs:
            d["_id"] = str(d["_id"])
        p = LAKE / "bronze" / "reviews" / f"ingest_date={ingest}" / "reviews.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("w", encoding="utf-8") as f:
            for d in docs:
                f.write(json.dumps(d, ensure_ascii=False) + "\n")
        st.update(rows_in=len(docs), rows_out=len(docs), rows_rejected=0)
    return pd.DataFrame(docs), last_id


def parse_rating(v):
    if isinstance(v, (int, np.integer)) and not isinstance(v, bool):
        return int(v), False
    m = re.match(r"^\s*(\d)", str(v))
    return (int(m.group(1)), True) if m else (None, True)


def transform_reviews(rv, omatcher, dq, qrows):
    if rv.empty:
        return pd.DataFrame()
    rv = rv.copy()
    pr = rv.rating.map(parse_rating)
    rv["rating_n"] = pr.map(lambda x: x[0])
    rv["rating_fixed"] = pr.map(lambda x: x[1])
    rv["outlet_code"] = rv.outlet_label.map(lambda s: omatcher.match(s)[0])
    rv["ts"] = pd.to_datetime(rv.created_at, utc=True).dt.tz_convert(WIB)
    rv["has_text"] = rv.text.fillna("").str.strip().ne("")
    rv["day"] = rv.ts.dt.date
    rv["dup"] = rv.has_text & rv.duplicated(["author_alias", "text", "outlet_code", "day"])
    valid_rating = rv.rating.map(lambda v: isinstance(v, (int, np.integer)) and 1 <= v <= 5)

    dq.record("C03", "S4", "raw", len(rv), rv.has_text.sum())
    dq.record("V02", "S4", "raw", len(rv), valid_rating.sum())
    dq.record("U03", "S4", "raw", len(rv), (~rv.dup).sum())
    dq.record("K03", "S4", "raw", len(rv), rv.outlet_label.isin(["KopiNusa " + n for n in
                                                                 ["Pandanaran", "Tembalang", "Banyumanik", "Slamet Riyadi",
                                                                  "Manahan", "Prawirotaman"]]).sum())
    bad = ~rv.rating_n.between(1, 5) | rv.outlet_code.isna()
    for r in rv[bad & ~rv.dup].itertuples():
        outlet_ok = pd.notna(r.outlet_code)
        qrows.append(dict(key=r.review_id, rule="V02" if outlet_ok else "K03",
                          reason="rating di luar 1-5" if outlet_ok else "outlet tidak terpetakan",
                          payload={"rating": r.rating, "outlet_label": r.outlet_label}))
    clean = rv[~bad & ~rv.dup].copy()
    feats = clean.text.fillna("").map(nlp.analyze).apply(pd.Series)
    clean = pd.concat([clean, feats], axis=1)

    dq.record("C03", "S4", "clean", len(clean), clean.has_text.sum())
    dq.record("V02", "S4", "clean", len(clean), clean.rating_n.between(1, 5).sum())
    dq.record("U03", "S4", "clean", len(clean), len(clean))
    dq.record("K03", "S4", "clean", len(clean), clean.outlet_code.notna().sum())
    return clean


# =========================================================================== PELANGGAN (MDM)
def build_customers(members, excel_phones):
    m = members.copy()
    m["e164"] = m.phone.map(mdm.normalize_phone)
    m["join_date"] = pd.to_datetime(m.join_date)
    x = excel_phones.dropna(subset=["phone"]).drop_duplicates("phone").copy()
    x["e164"] = x.phone.map(mdm.normalize_phone)
    return m, x


def golden_customers(m, x, dq):
    raw_std = m.phone.astype(str).str.match(r"^\+628\d{8,11}$").sum() + x.phone.astype(str).str.match(r"^\+628\d{8,11}$").sum()
    dq.record("V04", "S1-S2", "raw", len(m) + len(x), raw_std)
    dq.record("V04", "S1-S2", "clean", len(m) + len(x), m.e164.notna().sum() + x.e164.notna().sum())
    mv = m.dropna(subset=["e164"]).copy()
    mv["customer_hash"] = mv.e164.map(mdm.customer_hash)
    dq.record("U04", "S1-S2", "raw", len(mv), mv.customer_hash.nunique())
    mv = mv.sort_values(["customer_hash", "join_date", "member_id"])
    email_ok = mv.email.astype(str).str.match(r"^[\w.+-]+@[\w-]+\.[\w.]+$")
    mv["email_valid"] = mv.email.where(email_ok)
    g = mv.groupby("customer_hash").agg(member_since=("join_date", "min"), home_outlet=("home_outlet", "first"),
                                        gender=("gender", "first"), birth_date=("birth_date", "first"),
                                        full_name=("full_name", "first"), phone_e164=("e164", "first"),
                                        email=("email_valid", "first"), source_count=("member_id", "count"))
    xv = x.dropna(subset=["e164"]).copy()
    xv["customer_hash"] = xv.e164.map(mdm.customer_hash)
    xo = xv[~xv.customer_hash.isin(g.index)].drop_duplicates("customer_hash").set_index("customer_hash")
    xg = pd.DataFrame({"member_since": pd.NaT, "home_outlet": xo.outlet_code, "gender": None, "birth_date": None,
                       "full_name": None, "phone_e164": xo.e164, "email": None, "source_count": 1})
    gold = pd.concat([g, xg]).reset_index().rename(columns={"index": "customer_hash"})
    dq.record("U04", "S1-S2", "clean", len(gold), gold.customer_hash.nunique())
    mid2hash = dict(zip(mv.member_id, mv.customer_hash))
    phone2hash = dict(zip(xv.phone, xv.customer_hash))
    return gold, mid2hash, phone2hash


# =========================================================================== S5 CUACA
def transform_weather(log, ingest, dq):
    rows = []
    with log.step("extract_S5_weather", "snapshot Open-Meteo (data/external)", "bronze/weather") as st:
        for f in sorted((EXTERNAL / "weather").glob("open_meteo_*.json")):
            dest = LAKE / "bronze" / "weather" / f"ingest_date={ingest}" / f.name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, dest)
            city = f.name.split("_")[2].title()
            h = json.loads(f.read_text())["hourly"]
            for t, temp, hum, pr in zip(h["time"], h["temperature_2m"], h["relative_humidity_2m"], h["precipitation"]):
                rows.append((city, t, temp, hum, pr))
        st.update(rows_in=len(rows), rows_out=len(rows), rows_rejected=0)
    w = pd.DataFrame(rows, columns=["city", "time", "temperature_c", "humidity_pct", "precip_mm"])
    complete = w[["temperature_c", "precip_mm"]].notna().all(axis=1)
    dq.record("C04", "S5", "raw", len(w), complete.sum())
    dq.record("C04", "S5", "clean", len(w), complete.sum())
    ts = pd.to_datetime(w.time)
    w["full_date"], w["hour"] = ts.dt.date, ts.dt.hour
    w["is_raining"] = w.precip_mm >= 0.5
    w["weather_desc"] = np.select([w.precip_mm >= 7.6, w.precip_mm >= 2.5, w.precip_mm >= 0.5],
                                  ["Hujan lebat", "Hujan sedang", "Hujan ringan"], "Tidak hujan")
    return w.drop(columns="time")


# =========================================================================== LOAD
def load_dimensions(conn, outlets, prices, gold, weather, st):
    with conn.cursor() as cur:
        hol = pd.read_csv(EXTERNAL / "reference" / "libur_nasional_2026.csv", parse_dates=["tanggal"])
        hname = dict(zip(hol.tanggal.dt.date, hol.nama))
        days = pd.date_range("2026-05-01", "2026-12-31")
        dd = pd.DataFrame({"date_key": days.strftime("%Y%m%d").astype(int), "full_date": days.date,
                           "day_of_week": days.dayofweek + 1, "day_name": [HARI[d] for d in days.dayofweek],
                           "is_weekend": days.dayofweek >= 5, "week_of_year": days.isocalendar().week.values,
                           "month": days.month, "month_name": [BULAN[m - 1] for m in days.month],
                           "quarter": days.quarter, "year": days.year,
                           "is_holiday": [d in hname for d in days.date],
                           "holiday_name": [hname.get(d) for d in days.date],
                           "is_payday_window": (days.day >= 25) | (days.day <= 3)})
        upsert(cur, "dw.dim_date", dd, ["date_key"])
        dt = pd.DataFrame({"hour_key": range(24), "hour_label": [f"{h:02d}:00" for h in range(24)],
                           "daypart": ["Malam" if h < 6 or h >= 19 else "Pagi" if h < 11 else "Siang" if h < 15
                                       else "Sore" for h in range(24)]})
        upsert(cur, "dw.dim_time", dt, ["hour_key"])
        upsert(cur, "dw.dim_outlet", outlets[["outlet_code", "outlet_name", "city", "area_type", "pos_system",
                                              "open_hour", "close_hour"]], ["outlet_code"])
        pm = pd.read_sql("SELECT * FROM ref.product_master", conn)
        dp = prices.merge(pm, on="product_code")
        dp = pd.DataFrame({"product_code": dp.product_code, "product_name": dp.product_name, "category": dp.category,
                           "temperature": dp.temperature, "is_signature": dp.is_signature, "price": dp.price,
                           "valid_from": dp.valid_from,
                           "valid_to": pd.to_datetime(dp.valid_to).dt.date.where(dp.valid_to.notna(), date(9999, 12, 31)),
                           "is_current": dp.valid_to.isna()}).sort_values(["product_code", "valid_from"])
        upsert(cur, "dw.dim_product", dp, ["product_code", "valid_from"])
        upsert(cur, "dw.dim_channel", pd.DataFrame(CHANNELS, columns=["channel_key", "channel_code", "channel_name",
                                                                     "channel_group", "commission_rate"]), ["channel_key"])
        upsert(cur, "dw.dim_payment", pd.DataFrame(list(PAYMENTS.items()), columns=["method", "payment_key"]),
               ["payment_key"])
        upsert(cur, "dw.dim_review_platform", pd.DataFrame(list(PLATFORMS.items()),
                                                           columns=["platform_name", "platform_key"]), ["platform_key"])
        if gold is not None and not gold.empty:
            age = (pd.Timestamp("2026-11-01") - pd.to_datetime(gold.birth_date)).dt.days // 365
            band = pd.cut(age, [0, 17, 24, 34, 44, 120], labels=["<18", "18-24", "25-34", "35-44", "45+"])
            dc = pd.DataFrame({"customer_hash": gold.customer_hash, "member_since": pd.to_datetime(gold.member_since).dt.date,
                               "home_outlet": gold.home_outlet, "gender": gold.gender,
                               "age_band": band.astype(object).where(band.notna(), None),
                               "source_count": gold.source_count}).sort_values("customer_hash")
            upsert(cur, "dw.dim_customer", dc, ["customer_hash"])
            pii = gold[["customer_hash", "full_name", "phone_e164", "email", "birth_date"]]
            upsert(cur, "secure.customer_pii", pii, ["customer_hash"])
        if weather is not None:
            upsert(cur, "dw.dim_weather_hour", weather[["city", "full_date", "hour", "temperature_c", "humidity_pct",
                                                        "precip_mm", "is_raining", "weather_desc"]].sort_values(
                ["city", "full_date", "hour"]), ["city", "full_date", "hour"])
    conn.commit()
    st.update(rows_in=None, rows_out=None, rows_rejected=0, note="dim_date, time, outlet, product(SCD2), channel, "
                                                                 "payment, platform, customer, weather_hour")


def key_maps(conn):
    q = lambda s: pd.read_sql(s, conn)
    return dict(
        outlet=dict(q("SELECT outlet_code, outlet_key FROM dw.dim_outlet").values),
        city=dict(q("SELECT outlet_code, city FROM dw.dim_outlet").values),
        channel=dict(q("SELECT channel_code, channel_key FROM dw.dim_channel").values),
        commission=dict(q("SELECT channel_code, commission_rate FROM dw.dim_channel").values),
        payment=dict(q("SELECT method, payment_key FROM dw.dim_payment").values),
        customer=dict(q("SELECT customer_hash, customer_key FROM dw.dim_customer").values),
        product=q("SELECT product_code, product_key, valid_from, LEAST(valid_to, DATE '2099-12-31') AS valid_to "
                  "FROM dw.dim_product"),
        weather=q("SELECT city, full_date, hour, weather_hour_key FROM dw.dim_weather_hour"),
    )


def load_facts(conn, tx, ln, km, mid2hash, phone2hash, run_id):
    tx = tx.copy()
    tx["date"] = tx.trx_ts.dt.tz_convert(WIB).dt.tz_localize(None).dt.normalize()
    tx["hour_key"] = tx.trx_ts.dt.tz_convert(WIB).dt.hour
    tx["date_key"] = tx.date.dt.strftime("%Y%m%d").astype(int)
    tx["cust_hash"] = tx.member_id.map(mid2hash).fillna(tx.phone.map(phone2hash))
    tx["customer_key"] = tx.cust_hash.map(km["customer"])
    w = km["weather"].assign(full_date=lambda d: pd.to_datetime(d.full_date))
    tx["city"] = tx.outlet_code.map(km["city"])
    tx = tx.merge(w, left_on=["city", "date", "hour_key"], right_on=["city", "full_date", "hour"], how="left")

    ln = ln.merge(tx[["source_system", "source_trx_id", "date", "date_key", "hour_key", "outlet_code",
                      "channel_code", "customer_key", "is_cancelled"]], on=["source_system", "source_trx_id"])
    pk = km["product"].assign(valid_from=lambda d: pd.to_datetime(d.valid_from), valid_to=lambda d: pd.to_datetime(d.valid_to))
    ln = ln.reset_index(drop=True).reset_index().merge(pk, on="product_code")
    ln = ln[(ln.date >= ln.valid_from) & (ln.date <= ln.valid_to)].sort_values("index")
    ln["gross_amount"] = ln.qty * ln.unit_price

    agg = ln.groupby(["source_system", "source_trx_id"]).agg(items_count=("qty", "sum"), gross=("gross_amount", "sum"))
    tx = tx.merge(agg, on=["source_system", "source_trx_id"], how="inner")
    tx["commission_amount"] = (tx.gross * tx.channel_code.map(km["commission"]).astype(float)).round().astype(int)
    ft = pd.DataFrame({
        "source_system": tx.source_system, "source_trx_id": tx.source_trx_id, "date_key": tx.date_key,
        "hour_key": tx.hour_key, "outlet_key": tx.outlet_code.map(km["outlet"]),
        "channel_key": tx.channel_code.map(km["channel"]), "payment_key": tx.payment.map(km["payment"]).fillna(9),
        "customer_key": tx.customer_key.astype("Int64"), "weather_hour_key": tx.weather_hour_key.astype("Int64"),
        "trx_ts": tx.trx_ts, "items_count": tx.items_count, "gross_amount": tx.gross,
        "discount_amount": tx.discount_amount.astype(int), "commission_amount": tx.commission_amount,
        "net_amount": tx.gross - tx.discount_amount.astype(int) - tx.commission_amount,
        "wait_minutes": tx.wait_minutes, "is_cancelled": tx.is_cancelled, "load_path": "batch", "batch_id": run_id})
    fl = pd.DataFrame({
        "source_system": ln.source_system, "source_trx_id": ln.source_trx_id, "line_no": ln.line_no,
        "date_key": ln.date_key, "hour_key": ln.hour_key, "outlet_key": ln.outlet_code.map(km["outlet"]),
        "product_key": ln.product_key, "channel_key": ln.channel_code.map(km["channel"]),
        "customer_key": ln.customer_key.astype("Int64"), "qty": ln.qty, "unit_price": ln.unit_price,
        "gross_amount": ln.gross_amount, "is_cancelled": ln.is_cancelled, "load_path": "batch", "batch_id": run_id})
    with conn.cursor() as cur:
        n1 = upsert(cur, "dw.fact_transaction", ft.sort_values(["source_system", "source_trx_id"]),
                    ["source_system", "source_trx_id"])
        n2 = upsert(cur, "dw.fact_sales_line", fl.sort_values(["source_system", "source_trx_id", "line_no"]),
                    ["source_system", "source_trx_id", "line_no"])
    conn.commit()
    return n1, n2


def load_reviews(conn, rv, km, run_id):
    if rv.empty:
        return 0
    d = rv.ts.dt.tz_localize(None)
    fr = pd.DataFrame({"review_id": rv.review_id, "date_key": d.dt.strftime("%Y%m%d").astype(int), "hour_key": d.dt.hour,
                       "outlet_key": rv.outlet_code.map(km["outlet"]), "platform_key": rv.platform.map(PLATFORMS),
                       "rating": rv.rating_n.astype(int), "has_text": rv.has_text,
                       "word_count": rv.word_count.astype(int), "sentiment_score": rv.sentiment_score,
                       "sentiment_label": rv.sentiment_label,
                       **{f"asp_{a}": rv[f"asp_{a}"].astype(int) for a in nlp.ASPECT_NAMES}, "batch_id": run_id})
    rt = pd.DataFrame({"review_id": rv.review_id, "text_raw": rv.text, "text_clean": rv.text_clean})
    with conn.cursor() as cur:
        n = upsert(cur, "dw.fact_review", fr.sort_values("review_id"), ["review_id"])
        upsert(cur, "dw.review_text", rt.sort_values("review_id"), ["review_id"])
    conn.commit()
    return n


# =========================================================================== MAIN
def run(full: bool = False) -> int:
    ingest = date.today()
    conn = dw_connect()
    migrate(conn)
    log = RunLog(conn, "kopinusa_daily_batch" + (" (full)" if full else ""))
    dq = DQRecorder(conn, log.run_id)
    qrows: dict[str, list] = {"S1": [], "S2": [], "S3": [], "S4": []}
    print(f"== Batch run #{log.run_id} ({'FULL' if full else 'inkremental'}) ==")
    try:
        outlets, products, prices_raw, curated, ocurated = load_reference(conn, log)
        prices = price_lookup(prices_raw)
        pmatch = mdm.ProductMatcher(products.to_dict("records"), curated)
        omatch = mdm.OutletMatcher(outlets.to_dict("records"), ocurated)

        # ---------------- EXTRACT -> bronze
        trx, items, members = extract_pos(conn, log, ingest, full)
        xl, xl_files, xl_rows = extract_excel(conn, log, ingest, full)
        gof, grb, dl_files, dl_rows = extract_delivery(conn, log, ingest, full)
        rv_raw, rv_last = extract_reviews(conn, log, ingest, full)

        # ---------------- TRANSFORM (+ DQ raw/clean) -> silver
        with log.step("transform_S1_pos", "bronze/pos", "silver/sales") as st:
            tx1, ln1 = transform_pos(trx, items, outlets, prices, dq, qrows["S1"])
            st.update(rows_in=len(trx), rows_out=len(tx1), rows_rejected=len(qrows["S1"]))
        with log.step("transform_S2_excel + MDM produk", "bronze/legacy_excel", "silver/sales") as st:
            tx2, ln2, xphones, xstats = transform_excel(xl, outlets, prices, pmatch, dq, qrows["S2"])
            st.update(rows_in=len(xl), rows_out=len(ln2), rows_rejected=len(qrows["S2"]),
                      note=json.dumps(xstats))
        with log.step("transform_S3_delivery + MDM", "bronze/delivery", "silver/sales") as st:
            tx3, ln3 = transform_delivery(gof, grb, outlets, pmatch, omatch, dq, qrows["S3"])
            st.update(rows_in=len(gof) + len(grb), rows_out=len(tx3), rows_rejected=len(qrows["S3"]))
        with log.step("transform_S4_reviews + NLP", "bronze/reviews", "silver/reviews") as st:
            rv = transform_reviews(rv_raw, omatch, dq, qrows["S4"])
            st.update(rows_in=len(rv_raw), rows_out=len(rv), rows_rejected=len(qrows["S4"]))
        with log.step("mdm_customer_golden_record", "S1 member + S2 no HP", "dw.dim_customer") as st:
            m, x = build_customers(members, xphones if len(xphones) else pd.DataFrame(columns=["outlet_code", "phone"]))
            gold, mid2hash, phone2hash = golden_customers(m, x, dq)
            st.update(rows_in=len(m) + len(x), rows_out=len(gold), rows_rejected=0)
        weather = transform_weather(log, ingest, dq)

        tx = pd.concat([t for t in (tx1, tx2, tx3) if len(t)], ignore_index=True) if any(len(t) for t in (tx1, tx2, tx3)) else pd.DataFrame()
        ln = pd.concat([t for t in (ln1, ln2, ln3) if len(t)], ignore_index=True) if any(len(t) for t in (ln1, ln2, ln3)) else pd.DataFrame()
        if len(tx):
            write_parquet(tx.assign(trx_ts=tx.trx_ts.astype(str)), "silver", "sales/transaction")
            write_parquet(ln, "silver", "sales/sales_line")
        if len(rv):
            write_parquet(rv.drop(columns=["rating"]).assign(ts=rv.ts.astype(str)), "silver", "reviews/review")

        # ---------------- QUARANTINE + MDM queue
        for src, rows in qrows.items():
            quarantine(conn, log.run_id, src, rows)
        for a, (best, score) in pmatch.review.items():
            conn.execute("INSERT INTO gov.mdm_review_queue (entity, alias_norm, source, best_match, score) VALUES "
                         "('product', %s, 'pipeline', %s, %s) ON CONFLICT DO NOTHING", (a, best, score))
        conn.commit()

        # ---------------- DQ GATE
        failed = dq.gate()
        dq.flush()
        if failed:
            raise RuntimeError("DQ gate gagal (aturan kritis setelah pembersihan): " + ", ".join(failed))

        # ---------------- LOAD -> DW
        with log.step("load_dimensions", "silver + ref", "dw.dim_*") as st:
            load_dimensions(conn, outlets, prices_raw, gold, weather, st)
        km = key_maps(conn)
        with log.step("load_facts_sales", "silver/sales", "dw.fact_transaction + fact_sales_line") as st:
            n1, n2 = load_facts(conn, tx, ln, km, mid2hash, phone2hash, log.run_id) if len(tx) else (0, 0)
            st.update(rows_in=len(tx), rows_out=n1, rows_rejected=0, note=f"{n2} baris item")
        # Lambda: batch layer adalah penentu akhir. Transaksi POS yang DITOLAK batch tetapi
        # sempat dimuat jalur realtime (speed layer) dihapus dari DW agar kedua jalur konsisten.
        with log.step("reconcile_speed_layer", "silver/sales (S1) vs bronze/pos", "dw.fact_* load_path=realtime") as st:
            # semua transaksi POS yang diekstrak tetapi TIDAK lolos ke hasil bersih
            # (ditolak aturan kritis ATAU terdeteksi dobel)
            rejected = sorted(set(trx.trx_id) - set(tx1.source_trx_id)) if len(trx) else []
            rule_of = {r["key"]: r["rule"] for r in qrows["S1"]}           # yang tidak ada di sini = dobel (U01)
            with conn.cursor() as cur:
                cur.execute("DELETE FROM dw.fact_sales_line WHERE source_system = 'POS' AND load_path = 'realtime'"
                            " AND source_trx_id = ANY(%s)", (rejected,))
                cur.execute("DELETE FROM dw.fact_transaction WHERE source_system = 'POS' AND load_path = 'realtime'"
                            " AND source_trx_id = ANY(%s)", (rejected,))
                removed = cur.rowcount
                # catat setiap event realtime berstatus LOADED yang kini tidak ada di DW karena koreksi batch
                cur.execute("SELECT e.trx_id FROM rt.event_log e WHERE e.status = 'LOADED' AND e.trx_id = ANY(%s)"
                            " AND NOT EXISTS (SELECT 1 FROM dw.fact_transaction f WHERE f.source_system = 'POS'"
                            " AND f.source_trx_id = e.trx_id)", (rejected,))
                corr = [(t, log.run_id, rule_of.get(t, "U01"),
                         "dobel (retry kasir dalam 60 detik)" if t not in rule_of else "ditolak aturan kritis batch")
                        for (t,) in cur.fetchall()]
                cur.executemany("INSERT INTO rt.batch_correction (trx_id, run_id, rule_id, reason) VALUES"
                                " (%s,%s,%s,%s) ON CONFLICT (trx_id) DO NOTHING", corr)
            conn.commit()
            st.update(rows_in=len(rejected), rows_out=removed, rows_rejected=0,
                      note=f"{removed} transaksi realtime dikoreksi oleh batch")
        with log.step("load_fact_review", "silver/reviews", "dw.fact_review") as st:
            n3 = load_reviews(conn, rv, km, log.run_id)
            st.update(rows_in=len(rv), rows_out=n3, rows_rejected=0)

        # ---------------- T02 + watermark + file log
        last = pd.read_sql("SELECT o.outlet_code, max(f.date_key) AS last_key FROM dw.dim_outlet o LEFT JOIN "
                           "dw.fact_transaction f USING (outlet_key) GROUP BY 1", conn)
        target = int(last.last_key.max()) if last.last_key.notna().any() else 0
        dq.record("T02", "Batch", "clean", len(last), (last.last_key >= target).sum())
        dq.flush()
        # Watermark hanya dari baris yang waktunya tidak di masa depan: data kotor bertanggal masa depan
        # (aturan V03) tetap diekstrak & dikarantina, tetapi tidak boleh menggeser watermark.
        upd = pd.to_datetime(trx.updated_at, utc=True) if len(trx) else pd.Series(dtype="datetime64[ns, UTC]")
        upd = upd[upd <= pd.Timestamp.now(tz="UTC")]
        if len(upd):
            conn.execute("INSERT INTO gov.etl_watermark (source, last_value) VALUES ('S1', %s) ON CONFLICT (source) "
                         "DO UPDATE SET last_value=EXCLUDED.last_value, updated_at=clock_timestamp()",
                         (str(upd.max()),))
        if rv_last:
            conn.execute("INSERT INTO gov.etl_watermark (source, last_value) VALUES ('S4', %s) ON CONFLICT (source) "
                         "DO UPDATE SET last_value=EXCLUDED.last_value, updated_at=clock_timestamp()", (rv_last,))
        mark_files(conn, xl_files, log.run_id, xl_rows)
        mark_files(conn, dl_files, log.run_id, dl_rows)
        conn.commit()

        # ---------------- SERVING: refresh data mart (BLUEPRINT §9.4)
        with log.step("refresh_marts", "dw.fact_* + dw.dim_*", "mart.*") as st:
            # Enam mart di-refresh berurutan (+/- 6 detik). Tanpa kunci, transaksi realtime yang masuk
            # di tengah refresh hanya terbaca oleh mart yang di-refresh belakangan -> antar-mart tidak
            # konsisten. SHARE MODE menahan INSERT jalur realtime sampai COMMIT (baca tetap jalan),
            # sehingga semua mart melihat isi fakta yang sama. Waktu snapshot disimpan sebagai
            # watermark 'MART' untuk rekonsiliasi di pipeline.checks.
            conn.execute("LOCK TABLE dw.fact_transaction, dw.fact_sales_line IN SHARE MODE")
            snap = conn.execute("SELECT clock_timestamp()").fetchone()[0]
            res = conn.execute("SELECT mart_name, row_count, duration_ms FROM mart.refresh_all()").fetchall()
            conn.execute("INSERT INTO gov.etl_watermark (source, last_value) VALUES ('MART', %s) ON CONFLICT (source) "
                         "DO UPDATE SET last_value=EXCLUDED.last_value, updated_at=clock_timestamp()", (snap.isoformat(),))
            conn.commit()
            st.update(rows_in=None, rows_out=sum(r[1] for r in res), rows_rejected=0,
                      note="; ".join(f"{m}={n} baris/{d} ms" for m, n, d in res))
        log.finish("SUCCESS", f"pemicu: {TRIGGER}")
        print(f"== Selesai: run #{log.run_id} SUCCESS (pemicu: {TRIGGER}) ==")
        return 0
    except Exception as exc:
        conn.rollback()
        dq.flush()
        log.finish("FAILED", f"pemicu: {TRIGGER} | {str(exc)[:450]}")
        print(f"== GAGAL: {exc}")
        raise


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--full", action="store_true", help="proses ulang semua sumber")
    sys.exit(run(ap.parse_args().full))
