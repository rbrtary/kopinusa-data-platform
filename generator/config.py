"""
Konfigurasi generator data sumber KopiNusa.

Semua angka di sini adalah ASUMSI SIMULASI (bukan data riil perusahaan) dan
didokumentasikan di docs/BLUEPRINT.md. Data cuaca & kalender libur yang dipakai
untuk memodulasi permintaan adalah data RIIL (lihat data/external/).
"""

from datetime import date

SEED = 2026
START_DATE = date(2026, 5, 1)
END_DATE = date(2026, 10, 31)
PRICE_CHANGE_DATE = date(2026, 8, 1)   # kenaikan harga susu & mentega
DELIVERY_MARKUP = 1.2                  # harga di aplikasi ojol
PLATFORM_COMMISSION = 0.20

# ---------------------------------------------------------------------------
# Outlet (master data). base_trx = rata-rata transaksi offline per hari,
# base_delivery = rata-rata pesanan ojol per hari, capacity = transaksi/jam
# yang masih bisa dilayani sesuai SLA (fungsi jumlah barista).
# ---------------------------------------------------------------------------
OUTLETS = [
    dict(code="SMG01", name="KopiNusa Pandanaran", city="semarang", area="cbd",
         pos="modern", open=7, close=22, base_trx=230, base_delivery=34,
         capacity={"default": 36}, weekend=0.80, holiday=0.75),
    dict(code="SMG02", name="KopiNusa Tembalang", city="semarang", area="campus",
         pos="modern", open=8, close=23, base_trx=260, base_delivery=42,
         # Shift sore kekurangan barista: kapasitas turun jam 16-19
         capacity={"default": 34, 16: 24, 17: 24, 18: 24, 19: 24}, weekend=0.85, holiday=0.70),
    dict(code="SMG03", name="KopiNusa Banyumanik", city="semarang", area="residential",
         pos="modern", open=8, close=22, base_trx=170, base_delivery=38,
         capacity={"default": 28}, weekend=1.20, holiday=1.25),
    dict(code="SLO01", name="KopiNusa Slamet Riyadi", city="surakarta", area="city",
         pos="modern", open=7, close=22, base_trx=210, base_delivery=32,
         capacity={"default": 32}, weekend=1.05, holiday=1.05),
    dict(code="SLO02", name="KopiNusa Manahan", city="surakarta", area="residential",
         pos="legacy", open=8, close=22, base_trx=140, base_delivery=26,
         capacity={"default": 24}, weekend=1.20, holiday=1.20),
    dict(code="YGY01", name="KopiNusa Prawirotaman", city="yogyakarta", area="tourist",
         pos="legacy", open=9, close=23, base_trx=160, base_delivery=24,
         capacity={"default": 26}, weekend=1.30, holiday=1.45),
]

# Bobot relatif per jam untuk tiap karakter area (jam di luar jam buka diabaikan)
HOURLY_PROFILE = {
    "cbd":         {7: 1.6, 8: 2.0, 9: 1.4, 10: 0.9, 11: 1.1, 12: 1.6, 13: 1.4, 14: 0.8,
                    15: 0.9, 16: 1.2, 17: 1.3, 18: 0.9, 19: 0.6, 20: 0.5, 21: 0.3},
    "campus":      {8: 0.6, 9: 0.9, 10: 1.3, 11: 1.3, 12: 1.2, 13: 1.0, 14: 1.0, 15: 1.3,
                    16: 1.7, 17: 2.0, 18: 1.9, 19: 1.7, 20: 1.4, 21: 1.0, 22: 0.6},
    "residential": {8: 0.7, 9: 1.1, 10: 1.2, 11: 1.0, 12: 0.9, 13: 0.8, 14: 0.8, 15: 1.2,
                    16: 1.5, 17: 1.4, 18: 1.0, 19: 1.3, 20: 1.2, 21: 0.6},
    "city":        {7: 1.0, 8: 1.3, 9: 1.2, 10: 1.0, 11: 1.1, 12: 1.4, 13: 1.2, 14: 0.9,
                    15: 1.0, 16: 1.3, 17: 1.4, 18: 1.1, 19: 1.1, 20: 0.9, 21: 0.5},
    "tourist":     {9: 1.2, 10: 1.3, 11: 1.0, 12: 0.8, 13: 0.8, 14: 0.9, 15: 1.2, 16: 1.4,
                    17: 1.3, 18: 1.2, 19: 1.4, 20: 1.4, 21: 1.1, 22: 0.7},
}

# ---------------------------------------------------------------------------
# Master produk (sama dengan Lampiran A blueprint)
# family = menu dasar; varian Hot/Iced dipilih berdasarkan suhu riil.
# ---------------------------------------------------------------------------
PRODUCTS = [
    # code,   name,                    category,  temp,  price_may, price_aug, family,          weight
    ("KN-C01", "Espresso",               "Kopi",     "Hot",  18000, 18000, "espresso",      2.0),
    ("KN-C02", "Americano",              "Kopi",     "Hot",  22000, 22000, "americano",     8.0),
    ("KN-C03", "Americano",              "Kopi",     "Iced", 24000, 24000, "americano",     8.0),
    ("KN-C04", "Cappuccino",             "Kopi",     "Hot",  28000, 28000, "cappuccino",    5.0),
    ("KN-C05", "Caffe Latte",            "Kopi",     "Hot",  28000, 30000, "latte",        10.0),
    ("KN-C06", "Caffe Latte",            "Kopi",     "Iced", 30000, 32000, "latte",        10.0),
    ("KN-C07", "Es Kopi Susu Gula Aren", "Kopi",     "Iced", 22000, 24000, "aren",         22.0),
    ("KN-C08", "Kopi Susu Pandan",       "Kopi",     "Iced", 24000, 24000, "pandan",        9.0),
    ("KN-C09", "Kopi Tubruk",            "Kopi",     "Hot",  15000, 15000, "tubruk",        3.0),
    ("KN-C10", "V60 Manual Brew",        "Kopi",     "Hot",  30000, 30000, "v60",           2.5),
    ("KN-C11", "Mocha",                  "Kopi",     "Iced", 32000, 32000, "mocha",         4.0),
    ("KN-C12", "Caramel Macchiato",      "Kopi",     "Iced", 34000, 34000, "macchiato",     4.0),
    ("KN-N01", "Matcha Latte",           "Non-Kopi", "Hot",  28000, 28000, "matcha",        7.0),
    ("KN-N02", "Matcha Latte",           "Non-Kopi", "Iced", 30000, 30000, "matcha",        7.0),
    ("KN-N03", "Cokelat",                "Non-Kopi", "Hot",  25000, 25000, "cokelat",       6.0),
    ("KN-N04", "Cokelat",                "Non-Kopi", "Iced", 27000, 27000, "cokelat",       6.0),
    ("KN-N05", "Teh Tarik",              "Non-Kopi", "Hot",  18000, 18000, "tehtarik",      5.0),
    ("KN-N06", "Teh Tarik",              "Non-Kopi", "Iced", 20000, 20000, "tehtarik",      5.0),
    ("KN-N07", "Lemon Tea",              "Non-Kopi", "Iced", 18000, 18000, "lemontea",      4.0),
    ("KN-N08", "Red Velvet Latte",       "Non-Kopi", "Iced", 28000, 28000, "redvelvet",     3.0),
    ("KN-N09", "Air Mineral",            "Non-Kopi", "-",     8000,  8000, "air",           2.0),
    ("KN-F01", "Croissant Butter",       "Makanan",  "-",    22000, 25000, "croissant",     6.0),
    ("KN-F02", "Pisang Goreng Keju",     "Makanan",  "-",    20000, 20000, "pisang",        7.0),
    ("KN-F03", "Roti Bakar Cokelat Keju","Makanan",  "-",    22000, 22000, "rotibakar",     5.0),
    ("KN-F04", "Kentang Goreng",         "Makanan",  "-",    20000, 20000, "kentang",       8.0),
    ("KN-F05", "Nasi Goreng Kampung",    "Makanan",  "-",    32000, 32000, "nasgor",        6.0),
    ("KN-F06", "Mie Goreng Jawa",        "Makanan",  "-",    30000, 30000, "miegoreng",     5.0),
    ("KN-F07", "Donat Gula",             "Makanan",  "-",    10000, 10000, "donat",         4.0),
    ("KN-F08", "Cireng Rujak",           "Makanan",  "-",    18000, 18000, "cireng",        4.0),
    ("KN-F09", "Singkong Goreng",        "Makanan",  "-",    18000, 18000, "singkong",      3.0),
]
SIGNATURE = {"KN-C07", "KN-C08"}

# ---------------------------------------------------------------------------
# "Penyakit" penamaan menu (untuk menguji MDM). Tiap sistem punya kebiasaannya.
# ---------------------------------------------------------------------------
ALIASES_SLO02 = {  # kasir lama Manahan: singkatan & huruf kapital
    "KN-C01": ["ESPRESSO", "Espreso"], "KN-C02": ["AMERICANO PANAS", "Amerikano Hot"],
    "KN-C03": ["ES AMERICANO", "Amerikano Ice"], "KN-C04": ["CAPPUCINO", "Capucino"],
    "KN-C05": ["LATTE PANAS", "Cafe Latte Hot"], "KN-C06": ["ES LATTE", "Cafe Latte Ice"],
    "KN-C07": ["KOPSU AREN", "Es Kopsu Aren", "KOPI SUSU GULA AREN"],
    "KN-C08": ["KOPSU PANDAN", "Es Kopi Pandan"], "KN-C09": ["TUBRUK", "Kopi Tubruk"],
    "KN-C10": ["V60", "Manual Brew V60"], "KN-C11": ["ES MOCHA", "Mocca Ice"],
    "KN-C12": ["CARAMEL MACCHIATO", "Caramel Machiato"], "KN-N01": ["MATCHA PANAS", "Green Tea Latte Hot"],
    "KN-N02": ["ES MATCHA", "Green Tea Latte Ice"], "KN-N03": ["COKLAT PANAS", "Coklat Hot"],
    "KN-N04": ["ES COKLAT", "Coklat Ice"], "KN-N05": ["TEH TARIK PANAS"], "KN-N06": ["ES TEH TARIK"],
    "KN-N07": ["ES LEMON TEA", "Lemon Tea"], "KN-N08": ["RED VELVET", "Es Red Velvet"],
    "KN-N09": ["AIR MINERAL", "Aqua"], "KN-F01": ["CROISSANT", "Croisant Butter"],
    "KN-F02": ["PISGOR KEJU", "Pisang Goreng Keju"], "KN-F03": ["ROTI BAKAR COKJU", "Roti Bakar Coklat Keju"],
    "KN-F04": ["KENTANG", "French Fries"], "KN-F05": ["NASGOR KAMPUNG", "Nasi Goreng"],
    "KN-F06": ["MIE GORENG", "Mi Goreng Jawa"], "KN-F07": ["DONAT", "Donut Gula"],
    "KN-F08": ["CIRENG", "Cireng Rujak"], "KN-F09": ["SINGKONG", "Singkong Goreng Keju"],
}
ALIASES_YGY01 = {  # kasir lama Prawirotaman: campur bahasa Inggris (turis)
    "KN-C01": ["Espresso Shot"], "KN-C02": ["Hot Americano", "americano hot"],
    "KN-C03": ["Iced Americano", "americano ice"], "KN-C04": ["Cappuccino Hot", "cappuccino"],
    "KN-C05": ["Hot Latte", "Caffe Latte (H)"], "KN-C06": ["Iced Latte", "Caffe Latte (I)"],
    "KN-C07": ["Palm Sugar Coffee", "Es Kopi Susu Gula Aren", "kopi susu aren (ice)"],
    "KN-C08": ["Pandan Coffee", "Kopi Susu Pandan"], "KN-C09": ["Javanese Tubruk"],
    "KN-C10": ["V60 Pour Over", "Manual Brew"], "KN-C11": ["Iced Mocha"], "KN-C12": ["Iced Caramel Macchiato"],
    "KN-N01": ["Hot Matcha Latte"], "KN-N02": ["Iced Matcha Latte"], "KN-N03": ["Hot Chocolate"],
    "KN-N04": ["Iced Chocolate"], "KN-N05": ["Hot Teh Tarik"], "KN-N06": ["Iced Teh Tarik"],
    "KN-N07": ["Iced Lemon Tea"], "KN-N08": ["Red Velvet Latte"], "KN-N09": ["Mineral Water"],
    "KN-F01": ["Butter Croissant"], "KN-F02": ["Banana Fritter Cheese", "Pisang Goreng Keju"],
    "KN-F03": ["Choco Cheese Toast"], "KN-F04": ["French Fries", "Kentang Goreng"],
    "KN-F05": ["Nasi Goreng Kampung", "Village Fried Rice"], "KN-F06": ["Mie Goreng Jawa"],
    "KN-F07": ["Sugar Donut"], "KN-F08": ["Cireng Rujak"], "KN-F09": ["Fried Cassava"],
}


def delivery_name(platform: str, name: str, temp: str, code: str) -> str:
    """Nama menu di aplikasi ojol (format disimulasikan, bukan format resmi platform)."""
    label = name if temp in ("-",) else (f"{name} (Panas)" if temp == "Hot" else
                                         (name if name.startswith("Es ") else f"Es {name}"))
    if platform == "gofood":
        return f"{label} - Best Seller" if code in SIGNATURE else label
    return f"⭐ {label.upper()}" if code in SIGNATURE else label.upper()


# ---------------------------------------------------------------------------
# Laju "penyakit data" yang ditanam (dicatat di _generation_report.json)
# ---------------------------------------------------------------------------
DIRTY = dict(
    pos_retry_duplicate=0.003, pos_null_payment=0.005, pos_negative_qty=0.001, pos_future_ts=5,
    xls_total_mismatch=0.01, xls_blank_row=0.003, xls_duplicate_line=0.005, xls_missing_qty=0.002,
    dlv_cancelled=0.04, dlv_subtotal_mismatch=0.01,
    rev_duplicate=0.02, rev_empty_text=0.08, rev_invalid_rating=0.01,
    member_duplicate=0.03,
)

OUTLET_LABEL_VARIANTS = {
    "SMG01": ["KopiNusa Pandanaran", "Kopinusa pandanaran smg", "KOPI NUSA PANDANARAN"],
    "SMG02": ["KopiNusa Tembalang", "kopinusa tembalang (dkt undip)", "Kopi Nusa Tembalang"],
    "SMG03": ["KopiNusa Banyumanik", "kopinusa banyumanik", "KopiNusa Bnymnk"],
    "SLO01": ["KopiNusa Slamet Riyadi", "KopiNusa Solo Slamet Riyadi", "kopinusa sl riyadi"],
    "SLO02": ["KopiNusa Manahan", "Kopinusa manahan solo", "KOPINUSA MANAHAN"],
    "YGY01": ["KopiNusa Prawirotaman", "kopinusa prawirotaman jogja", "KopiNusa Prawirotaman Yogyakarta"],
}
