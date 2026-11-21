import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch

plt.rcParams["font.family"] = "DejaVu Sans"
fig, ax = plt.subplots(figsize=(13, 8.2), dpi=200)
ax.set_xlim(0, 130); ax.set_ylim(0, 82); ax.axis("off")

C = dict(src="#E8F1FB", srcb="#2F6DB5", int="#FFF4E0", intb="#C47F00", sto="#E9F6EC", stob="#2E8B57",
         con="#F3EAFB", conb="#7B3FB5", gov="#F2F2F2", govb="#555555")

def box(x, y, w, h, fc, ec, title=None, lines=(), tsize=9.5, lsize=8.2, bold=True, rad=1.2):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad=0.2,rounding_size={rad}",
                                fc=fc, ec=ec, lw=1.4))
    ty = y + h - 2.2
    if title:
        ax.text(x + w / 2, ty, title, ha="center", va="top", fontsize=tsize, weight="bold" if bold else "normal", color="#1a1a1a")
        ty -= 3.0
    for ln in lines:
        ax.text(x + w / 2, ty, ln, ha="center", va="top", fontsize=lsize, color="#222")
        ty -= 2.6

def arrow(x1, y1, x2, y2, color="#444", style="-|>", lw=1.3, ls="-"):
    ax.add_patch(FancyArrowPatch((x1, y1), (x2, y2), arrowstyle=style, mutation_scale=11, color=color, lw=lw, linestyle=ls))

# headers
heads = [(2, 28, "1. DATA SOURCES", C["srcb"]), (34, 30, "2. INTEGRATION & INGESTION", C["intb"]),
         (68, 30, "3. STORAGE & PROCESSING", C["stob"]), (102, 26, "4. CONSUMPTION & ANALYTICS", C["conb"])]
for x, w, t, c in heads:
    ax.add_patch(FancyBboxPatch((x, 76), w, 4.2, boxstyle="round,pad=0.2,rounding_size=0.8", fc=c, ec=c))
    ax.text(x + w / 2, 78.1, t, ha="center", va="center", fontsize=9.5, weight="bold", color="white")

# sources
srcs = [("S2 Kasir lama (2 outlet)", "Excel .xlsx · terstruktur kotor"),
        ("S3 GoFood & GrabFood", "JSON · semi-terstruktur"),
        ("S4 Ulasan pelanggan", "MongoDB · TIDAK terstruktur (teks)"),
        ("S5 Cuaca & libur nasional", "REST API + CSV · data riil"),
        ("S1 POS modern (4 outlet)", "PostgreSQL · terstruktur · realtime")]
sy = [64, 51.5, 39, 26.5, 14]
for (t, l), y in zip(srcs, sy):
    box(2, y, 27, 9.5, C["src"], C["srcb"], t, [l], tsize=8.6, lsize=7.6)

# integration
box(34, 47, 30, 26, C["int"], C["intb"], "Jalur BATCH (harian 02.00 WIB)",
    ["Apache Airflow + Python (pandas)", "Extract inkremental (watermark)", "Profil DQ raw → Transform",
     "MDM produk/outlet/pelanggan", "NLP ulasan (sentimen & aspek)", "DQ gate → Load (ETL)", "Refresh mart di DW (ELT)"],
    tsize=8.8, lsize=7.6)
box(34, 14, 30, 27, C["int"], C["intb"], "Jalur REALTIME (detik)",
    ["Trigger PostgreSQL di POS", "Tabel event outbox (anti hilang)", "pg_notify → LISTEN",
     "Stream processor: validasi DQ", "Upsert ke DW (load_path=realtime)", "Rekonsiliasi oleh batch", "(pola Lambda)"],
    tsize=8.8, lsize=7.6)

# storage
box(68, 54, 30, 19, C["sto"], C["stob"], "DATA LAKE (Parquet)",
    ["Bronze: data mentah, immutable", "Silver: data bersih & terstandar", "Quarantine: baris ditolak + alasan"],
    tsize=8.8, lsize=7.6)
box(68, 29, 30, 21, C["sto"], C["stob"], "DATA WAREHOUSE (PostgreSQL)",
    ["Star schema: 3 fakta, 9 dimensi", "dim_product SCD Type 2", "Speed layer: rt.event_log, KPI live",
     "Skema secure: PII terpisah"], tsize=8.8, lsize=7.6)
box(68, 14, 30, 11.5, C["sto"], C["stob"], "DATA MART per departemen",
    ["6 materialized view + view", "tersaring per outlet"], tsize=8.8, lsize=7.6)

# consumption
box(102, 51, 26, 22, C["con"], C["conb"], "DASHBOARD (Streamlit)",
    ["Deskriptif: KPI & monitor live", "Diagnostik: jam sibuk, menu,", "cuaca, keluhan pelanggan",
     "Prediktif: penjualan 7 hari", "Preskriptif: rekomendasi"], tsize=8.8, lsize=7.6)
box(102, 30, 26, 17, C["con"], C["conb"], "PENGGUNA (self-service)",
    ["Direktur · Operasional", "Manajer outlet (6)", "Marketing & CX · Keuangan", "Purchasing · Auditor"],
    tsize=8.8, lsize=7.6)
box(102, 14, 26, 12, C["con"], C["conb"], "LAPORAN KUALITAS DATA",
    ["skor 6 dimensi, raw vs clean", "katalog & lineage"], tsize=8.8, lsize=7.6)

# governance band
box(2, 1.2, 126, 9.6, C["gov"], C["govb"], "DATA MANAGEMENT & GOVERNANCE (lintas lapisan)",
    ["People: Owner · Steward · Custodian   |   Process: DQ 20 aturan, MDM, karantina   |   "
     "Policy: akses berbasis peran, retensi, UU PDP   |   Technology: role + RLS, masking PII, katalog, lineage, audit trail"],
    tsize=9, lsize=7.8)

# arrows sources -> integration: garis pengumpul batch + panah realtime S1
cx = 31.2
for y in sy:
    yc = y + 6.5 if y == 14 else y + 4.75
    ax.plot([29.4, cx], [yc, yc], color="#444", lw=1.3)
ax.plot([cx, cx], [14 + 6.5, sy[0] + 4.75], color="#444", lw=1.3)
arrow(cx, 60, 33.6, 60)
ax.text(32.4, 61.2, "batch", fontsize=7, color="#444", ha="center")
arrow(29.4, 16.5, 33.6, 16.5, color=C["srcb"], lw=1.9)
ax.text(31.5, 12.4, "event", fontsize=7, color=C["srcb"], ha="center")
# integration -> storage
arrow(64.4, 64, 67.6, 64)
arrow(64.4, 30, 67.6, 38, color=C["intb"], lw=1.6)
ax.text(64.6, 26.6, "detik", fontsize=7, color=C["intb"], ha="center")
arrow(83, 53.6, 83, 50.4); arrow(83, 28.6, 83, 25.9)
# storage -> consumption
arrow(98.4, 21, 101.6, 56); arrow(98.4, 42, 101.6, 62, color=C["intb"], lw=1.5)
arrow(115, 50.6, 115, 47.4); arrow(98.4, 18, 101.6, 19)

plt.tight_layout(pad=0.3)
plt.savefig("arsitektur.png", dpi=200, facecolor="white")
