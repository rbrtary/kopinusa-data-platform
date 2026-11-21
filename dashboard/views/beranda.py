import pathlib

import pandas as pd
import streamlit as st

import lib

lib.page_header("☕ KopiNusa Integrated Data Platform")
st.markdown(
    "Dashboard ini menyatukan **lima sumber data** jaringan kedai kopi KopiNusa (6 gerai di Semarang, "
    "Surakarta, dan Yogyakarta): POS modern, Excel kasir lama, GoFood/GrabFood, ulasan pelanggan, serta "
    "cuaca & kalender libur. Data diproses lewat jalur **batch** harian dan jalur **realtime**, disimpan di "
    "Data Lake dan Data Warehouse, lalu disajikan di sini sesuai hak akses persona yang dipilih di sidebar."
)

c1, c2 = st.columns([3, 2])
with c1:
    st.image(str(pathlib.Path(__file__).parent.parent / "assets" / "arsitektur.png"),
             caption="Arsitektur EDS KopiNusa (4 lapisan + tata kelola)", use_container_width=True)
with c2:
    st.subheader("Cara membaca")
    st.markdown(
        "| Halaman | Menjawab |\n|---|---|\n"
        "| 📊 Ringkasan Eksekutif | BQ2 · gerai & kanal mana yang tumbuh/turun |\n"
        "| ⚡ Monitoring Realtime | BQ1 · penjualan hari ini, saat ini |\n"
        "| ⏱️ Operasional & Jam Sibuk | BQ3 · jam sibuk & SLA 8 menit |\n"
        "| 🍽️ Menu Engineering | BQ4 · menu andalan vs membebani |\n"
        "| 💬 Suara Pelanggan | BQ6 · keluhan utama (teks + data POS) |\n"
        "| 🌦️ Cuaca, Prediksi & Rekomendasi | BQ5, BQ7 · efek cuaca, prediksi 7 hari |\n"
        "| ✅ Kualitas Data | BQ8 · seberapa bisa dipercaya |\n"
        "| 🛡️ Tata Kelola Data | katalog, lineage, akses, retensi, audit |"
    )
    st.info("Ganti **persona** di sidebar untuk melihat bagaimana hak akses dan Row-Level Security "
            "mengubah data yang tampil. Semua pembatasan ditegakkan oleh PostgreSQL.")

st.subheader("Hak akses persona ini")
with lib.guarded("kebijakan akses"):
    pol = lib.query("SELECT role_name, persona, purpose, allowed_data, row_scope, pii_access "
                    "FROM gov.access_policy WHERE role_name = %s",
                    ("kn_outlet_manager" if lib.role().startswith("mgr_") else lib.role(),))
    if len(pol):
        p = pol.iloc[0]
        a, b, c = st.columns(3)
        a.markdown(f"**Data yang boleh dibaca**  \n{p.allowed_data}")
        b.markdown(f"**Cakupan baris**  \n{p.row_scope}")
        c.markdown(f"**Akses data pribadi (PII)**  \n{p.pii_access}")

st.subheader("Kesegaran data")
with lib.guarded("kesegaran data"):
    fr = lib.query("SELECT item, last_update, detail FROM gov.v_data_freshness", cache=False)
    fr["last_update"] = pd.to_datetime(fr.last_update, utc=True).dt.tz_convert(lib.TZ).dt.strftime("%d-%m-%Y %H:%M WIB")
    st.dataframe(fr.rename(columns={"item": "Item", "last_update": "Terakhir diperbarui", "detail": "Keterangan"}),
                 hide_index=True, use_container_width=True)
    st.caption("Data operasional (transaksi, ulasan, pelanggan) adalah **data simulasi** ber-seed (`SEED=2026`); "
               "data cuaca riil dari Open-Meteo (CC BY 4.0) dan kalender libur SKB 3 Menteri 2026.")
