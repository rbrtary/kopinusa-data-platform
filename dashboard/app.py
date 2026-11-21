"""Dashboard KopiNusa Integrated Data Platform (Streamlit).

Jalankan:  streamlit run dashboard/app.py
Di Docker: layanan `dashboard` -> http://localhost:8501
"""

import streamlit as st

import lib

st.set_page_config(page_title="KopiNusa Data Platform", page_icon="☕", layout="wide")

lib.sidebar_persona()

pages = {
    "Ringkasan": [
        st.Page("views/beranda.py", title="Beranda", icon="🏠", default=True),
        st.Page("views/ringkasan.py", title="Ringkasan Eksekutif", icon="📊"),
        st.Page("views/realtime.py", title="Monitoring Realtime", icon="⚡"),
    ],
    "Analisis": [
        st.Page("views/operasional.py", title="Operasional & Jam Sibuk", icon="⏱️"),
        st.Page("views/menu.py", title="Menu Engineering", icon="🍽️"),
        st.Page("views/pelanggan.py", title="Suara Pelanggan", icon="💬"),
        st.Page("views/prediksi.py", title="Cuaca, Prediksi & Rekomendasi", icon="🌦️"),
    ],
    "Data": [
        st.Page("views/kualitas.py", title="Kualitas Data", icon="✅"),
        st.Page("views/tata_kelola.py", title="Tata Kelola Data", icon="🛡️"),
    ],
}
st.sidebar.divider()
st.sidebar.caption("PT KopiNusa Sejahtera (fiktif) · Final Project EDS · data simulasi ber-seed + cuaca riil Open-Meteo")
st.navigation(pages).run()
