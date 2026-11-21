"""Fungsi bersama dashboard KopiNusa.

Prinsip keamanan: aplikasi login sebagai `kn_dashboard` (role NOINHERIT, tanpa hak sendiri).
Setiap query dijalankan di dalam transaksi dengan `SET LOCAL ROLE <persona>`, sehingga
hak akses, Row-Level Security, dan masking yang berlaku adalah milik persona yang dipilih,
ditegakkan oleh PostgreSQL, bukan oleh kode dashboard.
"""

from __future__ import annotations

import contextlib
import os
from decimal import Decimal

import pandas as pd
import psycopg
import streamlit as st
from psycopg import errors, sql

DSN = os.getenv("DASHBOARD_DSN", "postgresql://kn_dashboard:kopinusa_dash@localhost:5434/kopinusa_dw")
TZ = "Asia/Jakarta"

OUTLETS = {
    "SMG01": "Pandanaran", "SMG02": "Tembalang", "SMG03": "Banyumanik",
    "SLO01": "Slamet Riyadi", "SLO02": "Manahan", "YGY01": "Prawirotaman",
}
LEGACY = {"SLO02", "YGY01"}                      # kasir lama (Excel) -> tidak realtime, tanpa waktu tunggu
OUTLET_COLORS = {"SMG01": "#6F4E37", "SMG02": "#C8102E", "SMG03": "#D4A373", "SLO01": "#2A9D8F",
                 "SLO02": "#457B9D", "YGY01": "#8E7DBE", "ALL": "#333333"}
# Kalender bisnis tambahan untuk model prediksi. Gerai berarea "campus" (dw.dim_outlet.area_type) sepi saat
# libur antarsemester karena mahasiswa pulang kampung. Asumsi kalender akademik 2025/2026: 1 Juli - 24 Agustus.
ACADEMIC_BREAKS = [("2026-07-01", "2026-08-24")]
CLASS_COLORS = {"Star": "#2A9D8F", "Plowhorse": "#E9C46A", "Puzzle": "#457B9D", "Dog": "#C8102E"}
CHANNEL_COLORS = {"Makan di tempat": "#6F4E37", "Bawa pulang": "#D4A373", "GoFood": "#C8102E", "GrabFood": "#2A9D8F",
                  "Offline (kasir lama, tak terinci)": "#A8A8A8"}

# persona -> (role database, penjelasan singkat)
PERSONAS = {
    "Direktur": ("kn_executive", "Semua gerai; data pelanggan hanya dalam bentuk termasking."),
    "Manajer Gerai": (None, "Hanya gerai yang dikelolanya (Row-Level Security)."),
    "Manajer Marketing & CX": ("kn_marketing", "Ulasan, sentimen, pelanggan termasking; tanpa data keuangan per kanal."),
    "Manajer Keuangan": ("kn_finance", "Penjualan & pendapatan per kanal; tanpa data pelanggan dan ulasan."),
    "Data Steward (BI)": ("kn_data_steward", "Baca semua kecuali PII mentah; mengelola kualitas data, MDM, retensi."),
    "Auditor Internal": ("kn_auditor", "Hanya jejak audit, kebijakan, dan katalog; tanpa data bisnis."),
}


class AccessDenied(Exception):
    """Ditolak oleh database karena persona tidak punya hak."""


class DbNotReady(Exception):
    """Database mati atau ETL belum pernah dijalankan (role/skema belum dibuat)."""


def _db_not_ready(e: Exception) -> None:
    st.error("⚠️ Data warehouse belum siap. Pastikan container `dw-db` berjalan dan pipeline batch sudah "
             "dijalankan minimal sekali (`docker compose run --rm etl`).  \n"
             f"Detail: `{e}`")
    st.stop()


# ------------------------------------------------------------------ persona
def sidebar_persona() -> None:
    st.sidebar.markdown("### 👤 Persona")
    label = st.sidebar.selectbox("Masuk sebagai", list(PERSONAS), key="persona_label",
                                 help="Dashboard berganti hak akses dengan SET ROLE di PostgreSQL.")
    role, desc = PERSONAS[label]
    if role is None:
        code = st.sidebar.selectbox("Gerai", list(OUTLETS), format_func=lambda c: f"{c} · {OUTLETS[c]}",
                                    index=1, key="persona_outlet")
        role = f"mgr_{code.lower()}"
        label = f"Manajer Gerai {OUTLETS[code]}"
    st.session_state["role"] = role
    st.session_state["role_label"] = label
    st.sidebar.caption(f"{desc}\n\nRole database: `{role}`")


def role() -> str:
    return st.session_state.get("role", "kn_executive")


def role_label() -> str:
    return st.session_state.get("role_label", "Direktur")


# ------------------------------------------------------------------ query
def _to_float(df: pd.DataFrame) -> pd.DataFrame:
    for c in df.columns:
        if df[c].dtype == object and df[c].map(lambda v: isinstance(v, Decimal)).any():
            df[c] = df[c].map(lambda v: float(v) if v is not None else None).astype(float)
    return df


def _run(as_role: str, q: str, params) -> pd.DataFrame:
    try:
        with psycopg.connect(DSN, autocommit=True, connect_timeout=5,
                             application_name="kopinusa_dashboard") as conn:
            with conn.transaction():
                conn.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(as_role)))
                cur = conn.execute(q, params)
                cols = [d.name for d in cur.description] if cur.description else []
                rows = cur.fetchall() if cur.description else []
    except errors.InsufficientPrivilege as e:
        raise AccessDenied(str(e).splitlines()[0]) from None
    except errors.RaiseException as e:                       # pesan dari fungsi gov.* (mis. alasan PII)
        raise AccessDenied(str(e).splitlines()[0]) from None
    except (psycopg.OperationalError, errors.UndefinedTable, errors.UndefinedObject, errors.InvalidSchemaName) as e:
        # database mati / ETL belum pernah jalan (role kn_dashboard, skema mart belum dibuat)
        raise DbNotReady(str(e).splitlines()[0] if str(e) else type(e).__name__) from None
    return _to_float(pd.DataFrame(rows, columns=cols))


@st.cache_data(ttl=300, show_spinner=False)
def _cached(as_role: str, q: str, params) -> pd.DataFrame:
    return _run(as_role, q, params)


def query(q: str, params: tuple | None = None, *, cache: bool = True, as_role: str | None = None) -> pd.DataFrame:
    r = as_role or role()
    try:
        return _cached(r, q, params) if cache else _run(r, q, params)
    except DbNotReady as e:
        _db_not_ready(e)


@contextlib.contextmanager
def guarded(what: str):
    """Bagian halaman yang mungkin ditolak database untuk persona tertentu."""
    try:
        yield
    except AccessDenied as e:
        st.warning(f"🔒 **{role_label()}** tidak berhak melihat **{what}**.  \n"
                   f"Ditolak langsung oleh PostgreSQL: `{e}`")


# ------------------------------------------------------------------ format
def rp(x: float | None, short: bool = True) -> str:
    if x is None or pd.isna(x):
        return "–"
    if short and abs(x) >= 1e9:
        return f"Rp{x / 1e9:,.2f} M".replace(",", "#").replace(".", ",").replace("#", ".")
    if short and abs(x) >= 1e6:
        return f"Rp{x / 1e6:,.1f} jt".replace(",", "#").replace(".", ",").replace("#", ".")
    return "Rp" + f"{x:,.0f}".replace(",", ".")


def num(x: float | None, dec: int = 0) -> str:
    if x is None or pd.isna(x):
        return "–"
    return f"{x:,.{dec}f}".replace(",", "#").replace(".", ",").replace("#", ".")


def pct(x: float | None, dec: int = 1) -> str:
    return "–" if x is None or pd.isna(x) else num(100 * x, dec) + "%"


def signed(x: float | None, fmt) -> str:
    return "–" if x is None or pd.isna(x) else ("+" if x >= 0 else "−") + fmt(abs(x))


def styled(df: pd.DataFrame, *, money=(), money_short=(), ints=(), dec: dict | None = None, pct: dict | None = None,
           signed_pct: dict | None = None, signed_money=()):
    """Format tampilan tabel gaya Indonesia (titik ribuan, koma desimal) tanpa mengubah nilai numeriknya,
    sehingga kolom tetap bisa diurutkan dengan benar. Nilai kosong ditampilkan sebagai '–'.
    pct/signed_pct: nilai sudah dalam persen (mis. 14.2 -> '14,2%')."""
    f = {}
    for c in money:
        f[c] = lambda v: rp(v, short=False)
    for c in money_short:
        f[c] = lambda v: rp(v)
    for c in ints:
        f[c] = lambda v: num(v)
    for c, d in (dec or {}).items():
        f[c] = lambda v, d=d: num(v, d)
    for c, d in (pct or {}).items():
        f[c] = lambda v, d=d: "–" if v is None or pd.isna(v) else num(v, d) + "%"
    for c, d in (signed_pct or {}).items():
        f[c] = lambda v, d=d: signed(v, lambda a: num(a, d) + "%")
    for c in signed_money:
        f[c] = lambda v: signed(v, lambda a: rp(a, short=False))
    # Streamlit selalu menampilkan sel null sebagai "None" (format Styler diabaikan untuk sel kosong),
    # jadi kolom yang punya nilai kosong diubah menjadi teks yang sudah diformat.
    df = df.copy()
    for c in [c for c in f if c in df.columns and df[c].isna().any()]:
        df[c] = df[c].map(f.pop(c))
    return df.style.format(f, na_rep="–")


def outlet_name(code: str) -> str:
    return "Semua gerai" if code == "ALL" else f"{code} · {OUTLETS.get(code, code)}"


def page_header(title: str, question: str | None = None, level: str | None = None) -> None:
    st.title(title)
    bits = []
    if question:
        bits.append(f"**Pertanyaan bisnis:** {question}")
    if level:
        bits.append(f"**Level analitik:** {level}")
    bits.append(f"**Persona:** {role_label()} (`{role()}`)")
    st.caption("  ·  ".join(bits))


def style_fig(fig, height: int = 380):
    has_title = bool(fig.layout.title and fig.layout.title.text)
    fig.update_layout(template="plotly_white", height=height, margin=dict(l=10, r=10, t=80 if has_title else 40, b=10),
                      legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0, title_text=""), font=dict(size=12))
    if has_title:                                       # judul di atas legenda, tidak saling menimpa
        fig.update_layout(title=dict(y=0.98, yanchor="top", x=0, xanchor="left", font=dict(size=14)))
    return fig


def batch_end_date(as_role: str):
    """Hari bisnis terakhir yang lengkap dari batch (data cuaca tersedia sampai tanggal ini)."""
    df = query("SELECT max(full_date) AS d FROM mart.daily_outlet_kpi WHERE avg_temp_c IS NOT NULL", as_role=as_role)
    return df.d.iloc[0]
