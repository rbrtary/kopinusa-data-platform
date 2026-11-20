"""
Generator data sumber KopiNusa (S1-S4) — deterministik dengan SEED tetap.

Keluaran (folder data/sources/):
  pos/*.csv                               S1  isi database POS modern (dimuat ke pos-db)
  legacy_pos_exports/<OUTLET>/*.xlsx      S2  ekspor Excel kasir lama (bulanan)
  delivery_exports/<platform>/*.json      S3  ekspor portal merchant GoFood / GrabFood
  reviews/reviews.jsonl                   S4  ulasan pelanggan (dimuat ke MongoDB)
  _generation_report.json                     jumlah baris & "penyakit data" yang ditanam

Permintaan disimulasikan, tetapi dimodulasi oleh data RIIL: cuaca per jam
(Open-Meteo) dan kalender libur nasional (SKB 3 Menteri).

Jalankan:  python -m generator.generate            (dari root repo)
"""

from __future__ import annotations

import csv
import json
import math
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
from openpyxl import Workbook

from generator import config as C

ROOT = Path(__file__).resolve().parent.parent
EXT = ROOT / "data" / "external"
OUT = ROOT / "data" / "sources"
WIB = timezone(timedelta(hours=7))

rng = np.random.default_rng(C.SEED)
REPORT: dict = {"seed": C.SEED, "period": [str(C.START_DATE), str(C.END_DATE)], "injected": defaultdict(int)}

PROD = {p[0]: dict(code=p[0], name=p[1], category=p[2], temp=p[3], price_may=p[4],
                   price_aug=p[5], family=p[6], weight=p[7]) for p in C.PRODUCTS}


# --------------------------------------------------------------------------- utilitas
def price_on(code: str, d: date) -> int:
    p = PROD[code]
    return p["price_aug"] if d >= C.PRICE_CHANGE_DATE else p["price_may"]


def daterange():
    d = C.START_DATE
    while d <= C.END_DATE:
        yield d
        d += timedelta(days=1)


def choice(seq, p=None):
    return seq[int(rng.choice(len(seq), p=p))]


def chance(prob: float) -> bool:
    return bool(rng.random() < prob)


def load_weather() -> dict:
    """{(kota, tanggal, jam): (suhu_C, hujan_mm)} dari snapshot Open-Meteo (riil)."""
    w = {}
    for city in ("semarang", "surakarta", "yogyakarta"):
        f = EXT / "weather" / f"open_meteo_{city}_{C.START_DATE}_{C.END_DATE}.json"
        h = json.loads(f.read_text())["hourly"]
        for t, temp, pr in zip(h["time"], h["temperature_2m"], h["precipitation"]):
            dt = datetime.fromisoformat(t)
            w[(city, dt.date(), dt.hour)] = (temp, pr)
    return w


def load_holidays() -> set[date]:
    with open(EXT / "reference" / "libur_nasional_2026.csv", encoding="utf-8") as f:
        return {date.fromisoformat(r["tanggal"]) for r in csv.DictReader(f)}


# --------------------------------------------------------------------------- pelanggan
FIRST = ["Budi", "Siti", "Agus", "Dewi", "Andi", "Rina", "Fajar", "Ayu", "Rizky", "Putri", "Dimas", "Nadia",
         "Yoga", "Intan", "Bayu", "Lestari", "Arif", "Maya", "Hendra", "Fitri", "Galih", "Sekar", "Wahyu",
         "Anisa", "Kevin", "Clara", "Michael", "Grace", "Bagus", "Ratna", "Eko", "Wulan", "Satria", "Dinda"]
LAST = ["Santoso", "Wijaya", "Pratama", "Lestari", "Saputra", "Hidayat", "Kurniawan", "Setiawan", "Wibowo",
        "Nugroho", "Susanto", "Purnomo", "Halim", "Gunawan", "Utami", "Rahmawati", "Siregar", "Tanoto"]
PREFIX = ["811", "812", "813", "821", "822", "852", "853", "877", "878", "881", "882", "895", "896", "857"]


def phone_variants(core: str) -> list[str]:
    """core = '81234567890' (tanpa 0/62). Format yang sama-sama berarti nomor ini."""
    return [f"0{core}", f"0{core[:3]}-{core[3:7]}-{core[7:]}", f"+62{core}", f"62{core}",
            f"0{core[:3]} {core[3:7]} {core[7:]}"]


def make_members():
    """Member loyalti. 3% orang terdaftar dua kali (di outlet lain) dengan format HP berbeda."""
    members, people = [], []
    per_outlet = {"SMG01": 1300, "SMG02": 1600, "SMG03": 900, "SLO01": 1100, "SLO02": 650, "YGY01": 550}
    n = 0
    for o in C.OUTLETS:
        for _ in range(per_outlet[o["code"]]):
            core = choice(PREFIX) + "".join(str(x) for x in rng.integers(0, 10, 8))
            fn, ln = choice(FIRST), choice(LAST)
            people.append(dict(core=core, first=fn, last=ln, home=o["code"],
                               gender=("P" if fn in {"Siti", "Dewi", "Rina", "Ayu", "Putri", "Nadia", "Intan",
                                                     "Lestari", "Maya", "Fitri", "Sekar", "Anisa", "Clara",
                                                     "Grace", "Ratna", "Wulan", "Dinda"} else "L"),
                               birth=date(int(rng.integers(1975, 2007)), int(rng.integers(1, 13)), int(rng.integers(1, 29))),
                               join=C.START_DATE - timedelta(days=int(rng.integers(30, 900)))))
    for p in people:
        n += 1
        email = f"{p['first'].lower()}.{p['last'].lower()}{int(rng.integers(1, 99))}@gmail.com"
        if chance(0.03):
            email = choice([f"{p['first'].lower()}@gmail", "-", ""])  # email tidak valid
            REPORT["injected"]["member_invalid_email"] += 1
        members.append(dict(member_id=f"M{n:05d}", full_name=f"{p['first']} {p['last']}",
                            phone=choice(phone_variants(p["core"])[:3]), email=email,
                            birth_date=str(p["birth"]), gender=p["gender"], home_outlet=p["home"],
                            join_date=str(p["join"]), _core=p["core"]))
    # Duplikat: orang yang sama mendaftar lagi di outlet lain
    for p in list(members):
        if p["home_outlet"] in ("SLO02", "YGY01"):
            continue  # outlet lama tidak punya tabel member di POS
        if chance(C.DIRTY["member_duplicate"]):
            n += 1
            other = choice([o["code"] for o in C.OUTLETS if o["pos"] == "modern" and o["code"] != p["home_outlet"]])
            members.append(dict(p, member_id=f"M{n:05d}", full_name=p["full_name"].upper(),
                                phone=choice(phone_variants(p["_core"])), home_outlet=other,
                                join_date=str(date.fromisoformat(p["join_date"]) + timedelta(days=int(rng.integers(5, 200))))))
            REPORT["injected"]["member_duplicate"] += 1
    return members


# --------------------------------------------------------------------------- permintaan
def iced_probability(temp: float) -> float:
    """Makin panas, makin banyak yang memilih minuman dingin (0.45 .. 0.90)."""
    return 0.45 + 0.45 / (1 + math.exp(-(temp - 28.0) / 1.6))


FAMILIES = defaultdict(list)
for code, p in PROD.items():
    FAMILIES[(p["category"] == "Makanan", p["family"])].append(code)
DRINK_FAMS = [f for (is_food, f) in FAMILIES if not is_food]
FOOD_FAMS = [f for (is_food, f) in FAMILIES if is_food]


def fam_weight(fam, is_food):
    return max(PROD[c]["weight"] for c in FAMILIES[(is_food, fam)])


DRINK_P = np.array([fam_weight(f, False) for f in DRINK_FAMS]); DRINK_P /= DRINK_P.sum()
FOOD_P = np.array([fam_weight(f, True) for f in FOOD_FAMS]); FOOD_P /= FOOD_P.sum()


def pick_items(temp: float, raining: bool) -> list[tuple[str, int]]:
    n_items = int(rng.choice([1, 2, 3, 4], p=[0.45, 0.33, 0.15, 0.07]))
    p_iced = iced_probability(temp) - (0.12 if raining else 0.0)
    items: dict[str, int] = {}
    for _ in range(n_items):
        if chance(0.72):
            fam = DRINK_FAMS[int(rng.choice(len(DRINK_FAMS), p=DRINK_P))]
            codes = FAMILIES[(False, fam)]
            if len(codes) == 2:
                want = "Iced" if chance(p_iced) else "Hot"
                code = next(c for c in codes if PROD[c]["temp"] == want)
            else:
                code = codes[0]
        else:
            fam = FOOD_FAMS[int(rng.choice(len(FOOD_FAMS), p=FOOD_P))]
            code = FAMILIES[(True, fam)][0]
        items[code] = items.get(code, 0) + (2 if chance(0.12) else 1)
    return list(items.items())


def demand_multiplier(o, d: date, holidays: set) -> float:
    m = 1.0
    if d.weekday() >= 5:
        m *= o["weekend"]
    if d in holidays:
        m *= o["holiday"]
    if d.day >= 25 or d.day <= 3:          # periode gajian
        m *= 1.08
    months = (d.year - C.START_DATE.year) * 12 + d.month - C.START_DATE.month
    m *= 1.0 + 0.015 * months               # pertumbuhan bisnis ~1,5%/bulan
    if o["area"] == "campus" and d.month in (7, 8) and d.day < 25:
        m *= 0.70                           # libur semester: mahasiswa pulang kampung
    return m


def wait_minutes(load: int, capacity: int) -> float:
    util = load / capacity
    w = 3.5 + 9.0 * max(0.0, util - 0.7) + float(rng.normal(0, 1.1))
    return round(max(1.0, w), 1)


PAY_METHODS = ["QRIS", "Tunai", "Debit", "E-Wallet"]
PAY_P = {"campus": [0.58, 0.17, 0.05, 0.20], "default": [0.45, 0.25, 0.10, 0.20]}


# --------------------------------------------------------------------------- simulasi utama
def simulate(weather, holidays, members):
    member_by_outlet = defaultdict(list)
    for m in members:
        member_by_outlet[m["home_outlet"]].append(m)

    pos_trx, pos_items, legacy_rows, deliveries = [], [], defaultdict(list), []
    review_seeds = []   # kandidat momen ulasan: (outlet, waktu, wait, item codes)

    for d in daterange():
        for o in C.OUTLETS:
            mult = demand_multiplier(o, d, holidays)
            prof = C.HOURLY_PROFILE[o["area"]]
            hours = [h for h in range(o["open"], o["close"]) if h in prof]
            wsum = sum(prof[h] for h in hours)
            seq = 0
            for h in hours:
                temp, rain_mm = weather[(o["city"], d, h)]
                raining = rain_mm >= 0.5
                rain_off = 0.55 if rain_mm >= 5 else (0.72 if raining else 1.0)
                rain_dlv = 1.70 if rain_mm >= 5 else (1.45 if raining else 1.0)
                lam = o["base_trx"] * prof[h] / wsum * mult * rain_off
                lam_d = o["base_delivery"] * prof[h] / wsum * mult * rain_dlv
                n_off, n_dlv = int(rng.poisson(lam)), int(rng.poisson(lam_d))
                cap = o["capacity"].get(h, o["capacity"]["default"])
                for _ in range(n_off):
                    seq += 1
                    ts = datetime(d.year, d.month, d.day, h, int(rng.integers(0, 60)), int(rng.integers(0, 60)), tzinfo=WIB)
                    items = pick_items(temp, raining)
                    wait = wait_minutes(n_off + n_dlv // 2, cap)
                    member = choice(member_by_outlet[o["code"]]) if chance(0.30) else None
                    pay = choice(PAY_METHODS, PAY_P.get(o["area"], PAY_P["default"]))
                    channel = "TAKEAWAY" if chance(0.55 if o["area"] in ("campus", "cbd") else 0.35) else "DINE_IN"
                    trx_id = f"TRX-{o['code']}-{d:%Y%m%d}-{seq:04d}"
                    if o["pos"] == "modern":
                        add_pos_trx(pos_trx, pos_items, trx_id, o, ts, wait, member, pay, channel, items, d)
                    else:
                        add_legacy_rows(legacy_rows[(o["code"], f"{d:%Y-%m}")], trx_id, o, ts, member, pay, items, d)
                    # Pelanggan yang menunggu lama lebih mungkin menulis ulasan (bias ulasan nyata)
                    if chance(0.07 if (o["pos"] == "modern" and wait > 8) else 0.015):
                        review_seeds.append((o["code"], ts, wait, [c for c, _ in items], "offline"))
                for _ in range(n_dlv):
                    ts = datetime(d.year, d.month, d.day, h, int(rng.integers(0, 60)), int(rng.integers(0, 60)), tzinfo=WIB)
                    items = pick_items(temp, raining)
                    deliveries.append(dict(outlet=o, ts=ts, items=items, d=d,
                                           platform="gofood" if chance(0.55) else "grabfood"))
                    if chance(0.012):
                        review_seeds.append((o["code"], ts, None, [c for c, _ in items], "delivery"))
    return pos_trx, pos_items, legacy_rows, deliveries, review_seeds


def add_pos_trx(trx, items_out, trx_id, o, ts, wait, member, pay, channel, items, d):
    lines, subtotal = [], 0
    for i, (code, qty) in enumerate(items, start=1):
        price = price_on(code, d)
        if chance(C.DIRTY["pos_negative_qty"]):
            qty = -qty
            REPORT["injected"]["pos_negative_qty"] += 1
        lines.append(dict(trx_id=trx_id, line_no=i, product_code=code, qty=qty, unit_price=price, line_total=qty * price))
        subtotal += qty * price
    discount = round(subtotal * 0.05) if member else 0
    served = ts + timedelta(minutes=wait)
    if chance(C.DIRTY["pos_null_payment"]):
        pay = None
        REPORT["injected"]["pos_null_payment"] += 1
    row = dict(trx_id=trx_id, outlet_code=o["code"], cashier_id=f"K-{o['code']}-{int(rng.integers(1, 4))}",
               member_id=member["member_id"] if member else None, channel=channel, payment_method=pay,
               created_at=ts.isoformat(), served_at=served.isoformat(), subtotal=subtotal,
               discount_amount=discount, total_amount=subtotal - discount, status="PAID",
               updated_at=served.isoformat())
    trx.append(row)
    items_out.extend(lines)
    # Duplikat akibat retry jaringan: isi sama, ID baru, waktu bergeser beberapa detik
    if chance(C.DIRTY["pos_retry_duplicate"]):
        dup_id = trx_id + "-R"
        shift = timedelta(seconds=int(rng.integers(2, 45)))
        trx.append(dict(row, trx_id=dup_id, created_at=(ts + shift).isoformat(),
                        served_at=(served + shift).isoformat(), updated_at=(served + shift).isoformat()))
        items_out.extend(dict(l, trx_id=dup_id) for l in lines)
        REPORT["injected"]["pos_retry_duplicate"] += 1


def rupiah(x: int) -> str:
    return "Rp " + f"{x:,}".replace(",", ".")


def add_legacy_rows(rows, trx_id, o, ts, member, pay, items, d):
    aliases = C.ALIASES_SLO02 if o["code"] == "SLO02" else C.ALIASES_YGY01
    phone = None
    if member:
        phone = choice(phone_variants(member["_core"]))
    nota = trx_id.replace("TRX-", "NT/" if o["code"] == "SLO02" else "INV-")
    for code, qty in items:
        price = price_on(code, d)
        total = qty * price
        if chance(C.DIRTY["xls_total_mismatch"]):
            total = total + choice([-2000, 1000, 5000, -price])
            REPORT["injected"]["xls_total_mismatch"] += 1
        q = qty
        if chance(C.DIRTY["xls_missing_qty"]):
            q = None
            REPORT["injected"]["xls_missing_qty"] += 1
        name = choice(aliases[code])
        if chance(0.05):
            name = name + "  "            # spasi ekstra di belakang
        rows.append(dict(ts=ts, nota=nota, name=name, qty=q, price=price, total=total, pay=pay, phone=phone,
                         code=code, true_qty=qty))
        if chance(C.DIRTY["xls_duplicate_line"]):
            rows.append(dict(rows[-1]))
            REPORT["injected"]["xls_duplicate_line"] += 1


# --------------------------------------------------------------------------- penulis keluaran
def write_csv(path: Path, rows: list[dict], fields: list[str]):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in fields})


def write_pos(members, pos_trx, pos_items):
    out = OUT / "pos"
    write_csv(out / "outlet.csv", [dict(outlet_code=o["code"], outlet_name=o["name"], city=o["city"].title(),
                                        area_type=o["area"], pos_system=o["pos"], open_hour=o["open"],
                                        close_hour=o["close"]) for o in C.OUTLETS],
              ["outlet_code", "outlet_name", "city", "area_type", "pos_system", "open_hour", "close_hour"])
    write_csv(out / "product.csv", [dict(product_code=p["code"], product_name=p["name"], category=p["category"],
                                         temperature=p["temp"], price=p["price_aug"]) for p in PROD.values()],
              ["product_code", "product_name", "category", "temperature", "price"])
    hist = []
    for p in PROD.values():
        hist.append(dict(product_code=p["code"], price=p["price_may"], valid_from="2026-01-01",
                         valid_to=str(C.PRICE_CHANGE_DATE - timedelta(days=1)) if p["price_aug"] != p["price_may"] else ""))
        if p["price_aug"] != p["price_may"]:
            hist.append(dict(product_code=p["code"], price=p["price_aug"], valid_from=str(C.PRICE_CHANGE_DATE), valid_to=""))
    write_csv(out / "product_price_history.csv", hist, ["product_code", "price", "valid_from", "valid_to"])
    modern = {o["code"] for o in C.OUTLETS if o["pos"] == "modern"}
    write_csv(out / "member.csv", [m for m in members if m["home_outlet"] in modern],
              ["member_id", "full_name", "phone", "email", "birth_date", "gender", "home_outlet", "join_date"])
    # Beberapa transaksi tercatat dengan jam sistem yang salah (tahun depan)
    for idx in rng.choice(len(pos_trx), size=C.DIRTY["pos_future_ts"], replace=False):
        r = pos_trx[int(idx)]
        for k in ("created_at", "served_at", "updated_at"):
            r[k] = r[k].replace("2026-", "2027-", 1)
        REPORT["injected"]["pos_future_ts"] += 1
    write_csv(out / "sales_transaction.csv", pos_trx,
              ["trx_id", "outlet_code", "cashier_id", "member_id", "channel", "payment_method", "created_at",
               "served_at", "subtotal", "discount_amount", "total_amount", "status", "updated_at"])
    write_csv(out / "sales_item.csv", pos_items, ["trx_id", "line_no", "product_code", "qty", "unit_price", "line_total"])


def write_legacy(legacy_rows):
    for (code, month), rows in sorted(legacy_rows.items()):
        wb = Workbook()
        ws = wb.active
        ws.title = "Penjualan"
        if code == "SLO02":
            ws.append(["No", "Tgl", "Jam", "No Nota", "Nama Menu", "Qty", "Harga", "Total", "Bayar", "No HP Member"])
            for i, r in enumerate(rows, start=1):
                if chance(C.DIRTY["xls_blank_row"]):
                    ws.append([None] * 10)
                    REPORT["injected"]["xls_blank_row"] += 1
                ws.append([i, r["ts"].strftime("%d/%m/%Y"), r["ts"].strftime("%H.%M"), r["nota"], r["name"], r["qty"],
                           rupiah(r["price"]), r["total"], r["pay"] or "", r["phone"] or ""])
        else:
            ws.append(["Tanggal Transaksi", "Invoice", "Item", "Jumlah", "Harga Satuan (Rp)", "Subtotal", "Metode", "Member"])
            for r in rows:
                if chance(C.DIRTY["xls_blank_row"]):
                    ws.append([None] * 8)
                    REPORT["injected"]["xls_blank_row"] += 1
                fmt = "%Y-%m-%d %H:%M" if chance(0.6) else "%d/%m/%Y %H:%M"   # format tanggal campur
                ws.append([r["ts"].strftime(fmt), r["nota"], r["name"], r["qty"], r["price"], r["total"],
                           r["pay"] or "", r["phone"] or ""])
        total = sum(r["total"] for r in rows)
        ws.append([])
        ws.append(["TOTAL", None, None, None, None, None, total] if code == "YGY01" else
                  [None, None, None, None, "TOTAL", None, None, total])
        REPORT["injected"]["xls_summary_row"] += 1
        path = OUT / "legacy_pos_exports" / code / f"Penjualan_{code}_{month}.xlsx"
        path.parent.mkdir(parents=True, exist_ok=True)
        wb.properties.created = datetime(2026, 11, 1)   # metadata tetap -> file identik antar-run
        wb.properties.modified = datetime(2026, 11, 1)
        wb.save(path)
        normalize_zip(path)
        REPORT["counts"].setdefault("legacy_lines", 0)
        REPORT["counts"]["legacy_lines"] += len(rows)
        REPORT["counts"].setdefault("legacy_files", 0)
        REPORT["counts"]["legacy_files"] += 1


def normalize_zip(path: Path):
    """File .xlsx = arsip zip yang menyimpan jam pembuatan. Dibuat tetap agar byte-nya identik antar-run."""
    import zipfile
    with zipfile.ZipFile(path) as z:
        entries = [(i.filename, z.read(i.filename)) for i in z.infolist()]
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in entries:
            if name == "docProps/core.xml":   # openpyxl selalu menulis jam simpan -> dibakukan
                import re
                data = re.sub(rb"(<dcterms:modified[^>]*>)[^<]*", rb"\g<1>2026-11-01T00:00:00Z", data)
            info = zipfile.ZipInfo(name, date_time=(2026, 11, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, data)


def deliv_price(code, d):
    return int(round(price_on(code, d) * C.DELIVERY_MARKUP / 1000.0)) * 1000


def write_delivery(deliveries):
    by_file = defaultdict(list)
    counters = defaultdict(int)
    for x in deliveries:
        o, d, ts, plat = x["outlet"], x["d"], x["ts"], x["platform"]
        counters[(plat, d.strftime("%y%m"))] += 1
        n = counters[(plat, d.strftime("%y%m"))]
        cancelled = chance(C.DIRTY["dlv_cancelled"])
        REPORT["injected"]["dlv_cancelled"] += int(cancelled)
        items = [(PROD[c], q, deliv_price(c, d)) for c, q in x["items"]]
        subtotal = sum(q * pr for _, q, pr in items)
        if plat == "gofood":
            if chance(C.DIRTY["dlv_subtotal_mismatch"]):
                subtotal -= 5000
                REPORT["injected"]["dlv_subtotal_mismatch"] += 1
            rec = {"order_id": f"GF-{d:%y%m}-{n:06d}",
                   "merchant": {"id": f"KN-{o['code']}", "name": o["name"]},
                   "created_at": ts.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),   # UTC!
                   "status": "CANCELLED" if cancelled else "COMPLETED",
                   "items": [{"name": C.delivery_name("gofood", p["name"], p["temp"], p["code"]),
                              "quantity": q, "price": pr} for p, q, pr in items],
                   "subtotal": subtotal,
                   "customer": {"id": f"cus_{int(rng.integers(10**7, 10**8))}"},
                   "rating": int(rng.choice([5, 5, 5, 4, 4, 3])) if chance(0.35) and not cancelled else None}
        else:
            rec = {"orderID": f"GRB-{o['code']}-{d:%Y%m%d}-{n:05d}",
                   "storeName": "KOPINUSA - " + o["name"].replace("KopiNusa ", "").upper(),
                   "orderTime": ts.strftime("%d/%m/%Y %H:%M"),                                  # WIB, teks
                   "orderState": "CANCELLED" if cancelled else "DELIVERED",
                   "itemList": [{"itemName": C.delivery_name("grabfood", p["name"], p["temp"], p["code"]),
                                 "quantity": str(q), "unitPrice": f"{pr:,}".replace(",", ".")} for p, q, pr in items],
                   "totalPrice": f"{subtotal:,}".replace(",", ".")}
        by_file[(plat, f"{d:%Y-%m}")].append((d, rec))

    months = sorted({m for _, m in by_file})
    for (plat, month), recs in sorted(by_file.items()):
        orders = [r for _, r in recs]
        # Ekspor GoFood bulan berikutnya ikut memuat pesanan hari terakhir bulan sebelumnya (tumpang tindih)
        if plat == "gofood" and months.index(month) > 0:
            prev = months[months.index(month) - 1]
            overlap = [r for d, r in by_file[(plat, prev)] if (d + timedelta(days=1)).month != d.month]
            orders = overlap + orders
            REPORT["injected"]["dlv_overlap_duplicate"] += len(overlap)
        if plat == "gofood":
            doc = {"merchant_export": {"platform": "GoFood", "period": month, "timezone": "UTC"}, "orders": orders}
        else:
            doc = {"exportMonth": month[5:] + "/" + month[:4], "platform": "GrabFood", "data": orders}
        path = OUT / "delivery_exports" / plat / f"{plat}_orders_{month}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    REPORT["counts"]["delivery_orders"] = len(deliveries)


# --------------------------------------------------------------------------- ulasan (S4)
POS_PHRASES = {
    "rasa": ["kopi susu arennya enak bgt", "rasanya mantul, manisnya pas", "kopinya strong tapi tetep smooth",
             "matcha nya enak ga terlalu manis", "pisgor kejunya juara", "rasa kopinya konsisten enak"],
    "suasana": ["tempatnya nyaman buat nugas", "suasananya cozy, wifi kenceng", "tempatnya adem dan estetik",
                "enak buat nongkrong rame2"],
    "pelayanan": ["baristanya ramah", "pelayanannya ramah dan sopan", "mas mbaknya friendly bgt"],
    "kecepatan": ["pesanan cepet jadi", "ga pake lama, cepat"],
    "harga": ["harga masih terjangkau", "worth it sama harganya"],
    "kebersihan": ["tempatnya bersih", "toilet bersih"],
}
NEG_PHRASES = {
    "rasa": ["kopinya agak hambar", "esnya kebanyakan jadi encer", "croissantnya keras kayak kemarin"],
    "suasana": ["tempatnya sempit dan berisik", "colokan dikit bgt"],
    "pelayanan": ["kasirnya jutek", "pesanan sempet salah", "pelayanannya kurang ramah"],
    "kecepatan": ["antri lama bgt", "nunggu hampir 20 menit baru jadi", "pelayanan lambat pas jam rame",
                  "lama bgt pesanannya, padahal ga terlalu rame", "antre panjang pas jam pulang kuliah"],
    "harga": ["harganya kemahalan", "agak mahal buat ukuran segitu", "harga naik terus ya skrg"],
    "kebersihan": ["meja kotor ga dibersihin", "lantainya lengket", "toiletnya kotor"],
}
CLOSERS_POS = ["", " 👍", " recommended!", " bakal balik lagi", " 🔥🔥", " mantap"]
CLOSERS_NEG = ["", " 😞", " tolong diperbaiki", " kecewa sih", " semoga dibenahi"]


def review_aspects(outlet, ts, wait, codes, kind):
    """Aturan 'kebenaran tersembunyi' yang nanti harus ditemukan oleh analitik."""
    neg, pos = [], []
    if wait is not None and wait > 8 and chance(0.80):
        neg.append("kecepatan")
    if outlet == "SLO02" and chance(0.22):
        neg.append("kebersihan")
    if outlet == "YGY01" and chance(0.20):
        neg.append("harga")
    if ts.date() >= C.PRICE_CHANGE_DATE and chance(0.06):
        neg.append("harga")
    if outlet == "SMG03" and ts.month == 9 and "KN-F01" in codes and chance(0.7):
        neg.append("rasa")       # masalah pasokan croissant di Banyumanik, September
    if kind == "delivery" and chance(0.10):
        neg.append("pelayanan")
    if chance(0.07):
        neg.append(choice(list(NEG_PHRASES)))
    for a in ["rasa", "suasana", "pelayanan", "harga", "kecepatan", "kebersihan"]:
        if a not in neg and chance({"rasa": 0.55, "suasana": 0.30, "pelayanan": 0.25}.get(a, 0.08)):
            pos.append(a)
    if outlet == "SMG01" and "suasana" not in neg and chance(0.3):
        pos.append("suasana")
    return list(dict.fromkeys(neg)), list(dict.fromkeys(pos))


def write_reviews(review_seeds):
    docs = []
    for i, (outlet, ts, wait, codes, kind) in enumerate(review_seeds, start=1):
        neg, pos = review_aspects(outlet, ts, wait, codes, kind)
        pos = [a for a in pos if a not in neg][:2]
        parts = [choice(NEG_PHRASES[a]) for a in neg] + [choice(POS_PHRASES[a]) for a in pos]
        if not parts:
            parts = [choice(POS_PHRASES["rasa"])]
            pos = ["rasa"]
        rng.shuffle(parts)
        text = ", ".join(parts)
        text = text[0].upper() + text[1:] if chance(0.5) else text
        text += choice(CLOSERS_NEG) if len(neg) > len(pos) else choice(CLOSERS_POS)
        score = len(pos) - 1.5 * len(neg)
        rating = int(np.clip(round(4.0 + 0.6 * score + rng.normal(0, 0.6)), 1, 5))
        platform = ("GoFood" if chance(0.55) else "GrabFood") if kind == "delivery" else \
                   ("Google Maps" if chance(0.85) else "GoFood")
        created = ts + timedelta(minutes=int(rng.integers(20, 600)))
        doc = {"review_id": f"RV-{i:06d}", "platform": platform,
               "outlet_label": choice(C.OUTLET_LABEL_VARIANTS[outlet]),
               "rating": rating, "text": text, "created_at": created.isoformat(),
               "author_alias": choice(FIRST)[0] + "***" + choice(["", " " + choice(LAST)[0] + "."]),
               "scraped_at": (created + timedelta(days=1)).date().isoformat()}
        if chance(C.DIRTY["rev_empty_text"]):
            doc["text"] = ""
            REPORT["injected"]["rev_empty_text"] += 1
        if chance(C.DIRTY["rev_invalid_rating"]):
            doc["rating"] = choice([0, 6, "5 bintang", "4/5"])
            REPORT["injected"]["rev_invalid_rating"] += 1
        docs.append(doc)
        if chance(C.DIRTY["rev_duplicate"]):
            docs.append(dict(doc, review_id=f"RV-{i:06d}-D", scraped_at=(created + timedelta(days=2)).date().isoformat()))
            REPORT["injected"]["rev_duplicate"] += 1
    path = OUT / "reviews" / "reviews.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for d in docs:
            f.write(json.dumps(d, ensure_ascii=False) + "\n")
    REPORT["counts"]["reviews"] = len(docs)


# --------------------------------------------------------------------------- main
def main():
    REPORT["counts"] = {}
    weather, holidays = load_weather(), load_holidays()
    members = make_members()
    pos_trx, pos_items, legacy_rows, deliveries, review_seeds = simulate(weather, holidays, members)
    write_pos(members, pos_trx, pos_items)
    write_legacy(legacy_rows)
    write_delivery(deliveries)
    write_reviews(review_seeds)
    REPORT["counts"].update(pos_transactions=len(pos_trx), pos_items=len(pos_items),
                            members=len([m for m in members if m["home_outlet"] not in ("SLO02", "YGY01")]))
    REPORT["injected"] = dict(sorted(REPORT["injected"].items()))
    (OUT / "_generation_report.json").write_text(json.dumps(REPORT, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(REPORT, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
