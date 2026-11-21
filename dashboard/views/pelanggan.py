import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

import lib

lib.page_header("💬 Suara Pelanggan", "BQ6 · Apa keluhan utama pelanggan per gerai, dan apakah terkait data operasional?",
                "Diagnostik (hybrid: teks ulasan + data POS)")
st.caption("Teks ulasan (MongoDB, tidak terstruktur) diolah NLP berbasis leksikon menjadi skor sentimen dan 6 aspek, "
           "lalu digabung dengan waktu tunggu dari POS pada gerai dan minggu yang sama (mart.customer_voice).")

ASPECTS = ["rasa", "harga", "pelayanan", "kecepatan", "suasana", "kebersihan"]

with lib.guarded("suara pelanggan (mart.customer_voice)"):
    cv = lib.query("SELECT * FROM mart.customer_voice ORDER BY week_start")
    if cv.empty:
        st.info("Belum ada data.")
        st.stop()
    cv["week_start"] = pd.to_datetime(cv.week_start)
    n = cv.review_count.sum()
    pos = (cv.pct_positive * cv.review_with_text).sum() / cv.review_with_text.sum()
    neg = (cv.pct_negative * cv.review_with_text).sum() / cv.review_with_text.sum()
    m = st.columns(4)
    m[0].metric("Ulasan", lib.num(n))
    m[1].metric("Rating rata-rata", lib.num((cv.avg_rating * cv.review_count).sum() / n, 2) + " ★")
    m[2].metric("Ulasan positif / negatif", f"{lib.pct(pos)} / {lib.pct(neg)}")
    m[3].metric("Indeks sentimen", lib.num(pos - neg, 2), help="% positif − % negatif (−1 s.d. 1)")

    st.subheader("Tingkat keluhan per aspek (% ulasan yang mengeluhkan aspek tersebut)")
    g = cv.groupby("outlet_code")[["review_count"] + [f"c_{a}" for a in ASPECTS]].sum()
    heat = g[[f"c_{a}" for a in ASPECTS]].div(g.review_count, axis=0) * 100
    heat.columns = ASPECTS
    heat.index = [lib.outlet_name(i) for i in heat.index]
    fig = px.imshow(heat, text_auto=".1f", aspect="auto", color_continuous_scale="OrRd",
                    labels={"x": "Aspek", "y": "Gerai", "color": "% keluhan"})
    st.plotly_chart(lib.style_fig(fig, 330), use_container_width=True)
    top = heat.stack().sort_values(ascending=False)
    msgs = [f"**{o}**: {a} ({v:.1f}%)" for (o, a), v in top.items() if v >= 10]
    if msgs:
        st.warning("Keluhan menonjol (≥ 10% ulasan): " + " · ".join(msgs))

    st.subheader("Bukti hybrid: keluhan \"lama/antre\" vs waktu tunggu nyata di POS")
    h = cv.dropna(subset=["pct_over_sla"]).copy()
    if len(h) >= 3:
        h["lewat_sla"] = h.pct_over_sla * 100
        h["keluhan_kecepatan"] = h.complaint_rate_kecepatan * 100
        r = np.corrcoef(h.lewat_sla, h.keluhan_kecepatan)[0, 1]
        fig = px.scatter(h, x="lewat_sla", y="keluhan_kecepatan", color="outlet_code", size="review_count",
                         color_discrete_map=lib.OUTLET_COLORS, hover_data={"week_start": "|%d-%m-%Y"},
                         labels={"lewat_sla": "% transaksi lewat SLA 8 menit (POS, per minggu)",
                                 "keluhan_kecepatan": "% ulasan mengeluhkan kecepatan (minggu yang sama)",
                                 "outlet_code": "Gerai"})
        b1, b0 = np.polyfit(h.lewat_sla, h.keluhan_kecepatan, 1)
        xs = np.linspace(h.lewat_sla.min(), h.lewat_sla.max(), 20)
        fig.add_trace(go.Scatter(x=xs, y=b0 + b1 * xs, mode="lines", name="tren", line=dict(color="#333", dash="dash")))
        c1, c2 = st.columns([3, 1])
        c1.plotly_chart(lib.style_fig(fig, 400), use_container_width=True)
        c2.metric("Korelasi (Pearson r)", lib.num(r, 2))
        c2.caption(f"Setiap kenaikan 10 poin persentase transaksi yang lewat SLA berkaitan dengan "
                   f"{lib.num(b1 * 10, 1)} poin persentase lebih banyak ulasan yang mengeluhkan kecepatan. "
                   "Titik = satu gerai pada satu minggu (hanya gerai POS modern yang mencatat waktu tunggu).")
    else:
        st.info("Data waktu tunggu tidak tersedia untuk gerai ini (kasir lama).")

    st.subheader("Tren sentimen (rata-rata bergerak 4 minggu)")
    tr = cv.sort_values("week_start").assign(
        smooth=lambda x: x.groupby("outlet_code").sentiment_index.transform(lambda s: s.rolling(4, min_periods=2).mean()))
    fig = px.line(tr, x="week_start", y="smooth", color="outlet_code", color_discrete_map=lib.OUTLET_COLORS,
                  labels={"week_start": "Minggu", "smooth": "Indeks sentimen", "outlet_code": "Gerai"})
    st.plotly_chart(lib.style_fig(fig, 320), use_container_width=True)
    st.caption("Jumlah ulasan per gerai per minggu kecil (± 25), sehingga angka mingguan dihaluskan agar tren terbaca.")

st.subheader("Contoh ulasan negatif")
with lib.guarded("teks ulasan (dw.review_text)"):
    c1, c2 = st.columns(2)
    outs = lib.query("SELECT DISTINCT o.outlet_code FROM dw.fact_review r JOIN dw.dim_outlet o USING (outlet_key) ORDER BY 1")
    o = c1.selectbox("Gerai", outs.outlet_code.tolist(), format_func=lib.outlet_name, key="rv_outlet")
    a = c2.selectbox("Aspek dikeluhkan", ASPECTS, index=3)
    rv = lib.query(
        f"SELECT d.full_date, p.platform_name, r.rating, round(r.sentiment_score, 2) AS sentimen, t.text_raw "
        f"FROM dw.fact_review r JOIN dw.review_text t USING (review_id) JOIN dw.dim_outlet o USING (outlet_key) "
        f"JOIN dw.dim_date d USING (date_key) JOIN dw.dim_review_platform p USING (platform_key) "
        f"WHERE o.outlet_code = %s AND r.asp_{a} = -1 AND t.text_raw IS NOT NULL ORDER BY d.full_date DESC LIMIT 8",
        (o,))
    if rv.empty:
        st.info("Tidak ada ulasan negatif untuk aspek ini.")
    else:
        st.dataframe(rv.rename(columns={"full_date": "Tanggal", "platform_name": "Platform", "rating": "Rating",
                                        "sentimen": "Skor sentimen", "text_raw": "Ulasan"}),
                     hide_index=True, use_container_width=True)
