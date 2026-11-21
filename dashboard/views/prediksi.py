import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error, mean_absolute_percentage_error

import lib

lib.page_header("🌦️ Cuaca, Prediksi & Rekomendasi",
                "BQ5 · pengaruh cuaca & libur · BQ7 · prediksi 7 hari ke depan", "Diagnostik · Prediktif · Preskriptif")

# hasil prediksi dipakai tab Rekomendasi; dibuang dulu agar tidak terbawa saat persona berganti
st.session_state.pop("forecast_total", None)
tab1, tab2, tab3 = st.tabs(["🌧️ Efek cuaca", "📈 Prediksi 7 hari", "🧭 Rekomendasi"])

# ------------------------------------------------------------------ 1. efek cuaca
with tab1, lib.guarded("efek cuaca (mart.weather_effect)"):
    we = lib.query("SELECT * FROM mart.weather_effect")
    outs = sorted(we.outlet_code.unique(), key=lambda c: (c != "ALL", c))
    o = st.selectbox("Gerai", outs, format_func=lib.outlet_name, key="we_outlet")
    d = we[we.outlet_code == o].copy()
    d["kondisi"] = np.where(d.is_raining, "Hujan", "Tidak hujan")
    d["suhu"] = d.temp_band.str[3:]
    d = d.sort_values("temp_band")
    c1, c2, c3 = st.columns(3)
    for col, y, title in [(c1, "avg_trx_per_hour", "Transaksi per jam buka"),
                          (c2, "delivery_share", "Porsi delivery"), (c3, "iced_share", "Porsi minuman dingin")]:
        col.markdown(f"**{title}**")
        dd = d.assign(v=d[y] * (100 if "share" in y else 1))
        fig = px.bar(dd, x="suhu", y="v", color="kondisi", barmode="group",
                     color_discrete_map={"Hujan": "#457B9D", "Tidak hujan": "#E9C46A"},
                     labels={"suhu": "Suhu", "v": title + (" (%)" if "share" in y else ""), "kondisi": ""})
        col.plotly_chart(lib.style_fig(fig, 340), use_container_width=True)
    w = d.groupby("is_raining").apply(lambda x: pd.Series({
        "trx": x.trx.sum() / x.open_hours.sum(), "dlv": x.delivery_trx.sum() / x.trx.sum()}), include_groups=False)
    hot, cool = d[d.temp_band.str.startswith("5")], d[d.temp_band.str.startswith("1")]
    if True in w.index and False in w.index:
        st.info(f"Saat **hujan**, porsi delivery {lib.pct(w.loc[True, 'dlv'])} dibanding {lib.pct(w.loc[False, 'dlv'])} "
                f"saat tidak hujan, dan transaksi per jam {lib.num(w.loc[True, 'trx'], 1)} vs {lib.num(w.loc[False, 'trx'], 1)}. "
                + (f"Porsi minuman dingin naik dari {lib.pct(cool.iced_qty.sum() / cool.drink_qty.sum())} (suhu < 26°C) "
                   f"menjadi {lib.pct(hot.iced_qty.sum() / hot.drink_qty.sum())} (suhu ≥ 32°C)."
                   if len(hot) and len(cool) else ""))
    st.caption("Satuan analisis: 1 jam buka gerai (termasuk jam tanpa transaksi), dari cuaca riil Open-Meteo per kota.")

# ------------------------------------------------------------------ 2. prediksi
def in_break(dates: pd.Series) -> pd.Series:
    d = pd.to_datetime(dates)
    hit = pd.Series(False, index=dates.index)
    for a, b in lib.ACADEMIC_BREAKS:
        hit |= d.between(pd.Timestamp(a), pd.Timestamp(b))
    return hit


def features(df: pd.DataFrame, t0: pd.Timestamp, campus: bool = False) -> pd.DataFrame:
    X = pd.get_dummies(df.day_name.astype(pd.CategoricalDtype(
        ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"])), prefix="hari", drop_first=True, dtype=float)
    X["is_holiday"] = df.is_holiday.astype(float).values
    X["is_payday_window"] = df.is_payday_window.astype(float).values
    X["avg_temp_c"] = df.avg_temp_c.astype(float).values
    X["rain_hours"] = df.rain_hours.astype(float).values
    X["t"] = (pd.to_datetime(df.full_date) - t0).dt.days.values
    if campus:                       # tanpa fitur ini, efek libur semester "dituduhkan" ke cuaca kemarau
        X["libur_kampus"] = in_break(df.full_date).astype(float).values
    return X


with tab2, lib.guarded("data latih prediksi (mart.daily_outlet_kpi)"):
    kp = lib.query("SELECT full_date, outlet_code, day_name, is_holiday, is_payday_window, avg_temp_c, rain_hours, "
                   "gross_revenue, trx_count FROM mart.daily_outlet_kpi WHERE avg_temp_c IS NOT NULL ORDER BY full_date")
    kp["full_date"] = pd.to_datetime(kp.full_date)
    outs = sorted(kp.outlet_code.unique())
    c1, c2 = st.columns([1, 2])
    o = c1.selectbox("Gerai", outs, index=outs.index("SMG02") if "SMG02" in outs else 0,
                     format_func=lib.outlet_name, key="pr_outlet")
    d = kp[kp.outlet_code == o].reset_index(drop=True)
    try:
        area = lib.query("SELECT area_type FROM dw.dim_outlet WHERE outlet_code = %s", (o,)).area_type.iloc[0]
    except (lib.AccessDenied, IndexError):
        area = None
    campus = area == "campus"
    t0, last = d.full_date.min(), d.full_date.max()
    test_start = last - pd.Timedelta(days=30)
    X, y = features(d, t0, campus), d.gross_revenue.values
    tr, te = d.full_date < test_start, d.full_date >= test_start
    model = LinearRegression().fit(X[tr], y[tr])
    pred_te = model.predict(X[te])
    mae, mape = mean_absolute_error(y[te], pred_te), mean_absolute_percentage_error(y[te], pred_te)

    m = st.columns(4)
    m[0].metric("MAE (data uji)", lib.rp(mae, short=False), help="Rata-rata selisih absolut prediksi vs aktual per hari")
    m[1].metric("MAPE (data uji)", lib.pct(mape), help="Rata-rata selisih dalam persen")
    m[2].metric("Data latih", f"{int(tr.sum())} hari", f"{t0:%d-%m} s.d. {test_start - pd.Timedelta(days=1):%d-%m-%Y}",
                delta_color="off")
    m[3].metric("Data uji", f"{int(te.sum())} hari", f"{test_start:%d-%m} s.d. {last:%d-%m-%Y}", delta_color="off")
    c2.caption("Model: regresi linear (materi DW & BI) pendapatan harian per gerai dengan fitur hari dalam minggu, "
               "libur nasional, masa gajian, suhu rata-rata & jam hujan saat jam buka (cuaca riil), dan tren waktu"
               + (", ditambah **libur semester kampus** karena gerai ini berada di area kampus" if campus else "")
               + ". Dievaluasi pada 31 hari terakhir yang tidak dipakai melatih.")

    # model final dilatih ulang dengan seluruh data untuk prediksi ke depan
    final = LinearRegression().fit(X, y)
    st.markdown("**Asumsi cuaca 7 hari ke depan (what-if)**: data prakiraan tidak tersedia di prototipe, jadi geser "
                "slider untuk mensimulasikan skenario. Nilai awal = rata-rata 14 hari terakhir.")
    s1, s2 = st.columns(2)
    recent = d[d.full_date > last - pd.Timedelta(days=14)]
    temp = s1.slider("Suhu rata-rata saat jam buka (°C)", 24.0, 34.0, float(round(recent.avg_temp_c.mean(), 1)), 0.5)
    rain = s2.slider("Jam hujan per hari", 0, 12, int(round(recent.rain_hours.mean())))
    fut = lib.query("SELECT full_date, day_name, is_holiday, is_payday_window FROM dw.dim_date "
                    "WHERE full_date > %s ORDER BY full_date LIMIT 7", (last.date(),))
    fut["full_date"] = pd.to_datetime(fut.full_date)
    fut["avg_temp_c"], fut["rain_hours"] = temp, rain
    fut["prediksi"] = final.predict(features(fut, t0, campus))

    fig = go.Figure()
    fig.add_trace(go.Scatter(x=d.full_date, y=d.gross_revenue, name="Aktual", line=dict(color="#6F4E37")))
    fig.add_trace(go.Scatter(x=d.full_date[te], y=pred_te, name="Prediksi pada data uji",
                             line=dict(color="#E76F51", dash="dot")))
    fig.add_trace(go.Scatter(x=fut.full_date, y=fut.prediksi, name="Prediksi 7 hari", mode="lines+markers",
                             line=dict(color="#2A9D8F", width=3)))
    fig.add_vrect(x0=test_start, x1=last, fillcolor="#F4A261", opacity=0.08, line_width=0, annotation_text="periode uji")
    fig.update_layout(yaxis_title="Pendapatan kotor harian (Rp)")
    st.plotly_chart(lib.style_fig(fig, 420), use_container_width=True)

    a, b = st.columns([3, 2])
    ft = fut.assign(Tanggal=fut.full_date.dt.strftime("%d-%m-%Y"), Libur=fut.is_holiday.map({True: "ya", False: ""}),
                    Gajian=fut.is_payday_window.map({True: "ya", False: ""}))
    a.dataframe(ft[["Tanggal", "day_name", "Libur", "Gajian", "prediksi"]].rename(
        columns={"day_name": "Hari", "prediksi": "Prediksi pendapatan"}).pipe(lib.styled, money=["Prediksi pendapatan"]),
        hide_index=True, use_container_width=True)
    a.metric("Total prediksi 7 hari", lib.rp(fut.prediksi.sum(), short=False))
    coef = pd.Series(final.coef_, index=X.columns)
    eff = pd.DataFrame({"Faktor": ["Hari libur nasional", "Masa gajian (tgl 25–3)", "Suhu +1°C", "Hujan +1 jam",
                                   "Tren per hari"],
                        "Pengaruh terhadap pendapatan harian": [coef["is_holiday"], coef["is_payday_window"],
                                                                coef["avg_temp_c"], coef["rain_hours"], coef["t"]]})
    if campus:
        eff.loc[len(eff)] = ["Libur semester kampus", coef["libur_kampus"]]
    b.markdown("**Interpretasi model** (koefisien regresi)")
    b.dataframe(lib.styled(eff, signed_money=["Pengaruh terhadap pendapatan harian"]),
                hide_index=True, use_container_width=True)
    st.session_state["forecast_total"] = (o, fut.prediksi.sum(), rain, temp)

# ------------------------------------------------------------------ 3. rekomendasi
with tab3:
    st.caption("Rekomendasi berbasis aturan yang diturunkan dari data (level preskriptif). Setiap butir menyertakan buktinya.")
    recs = []
    try:
        hl = lib.query("SELECT outlet_code, day_name, hour_label, pct_over_sla, avg_wait_min FROM mart.hourly_load "
                       "WHERE pct_over_sla >= 0.30 ORDER BY pct_over_sla DESC")
        for code, g in hl.groupby("outlet_code"):
            top = g.iloc[0]
            hours = ", ".join(sorted(g.hour_label.unique()))
            recs.append(("⏱️ Operasional", f"Tambah 1 barista di **{lib.outlet_name(code)}** pada jam **{hours}**.",
                         f"{len(g)} slot jam melewati SLA ≥ 30%; terburuk {top.day_name} {top.hour_label} "
                         f"({lib.pct(top.pct_over_sla)} transaksi > 8 menit, rata-rata {lib.num(top.avg_wait_min, 2)} menit)."))
    except lib.AccessDenied:
        pass
    try:
        we = lib.query("SELECT is_raining, sum(trx) trx, sum(delivery_trx) dlv FROM mart.weather_effect "
                       "WHERE outlet_code = 'ALL' GROUP BY is_raining")
        hot = lib.query("SELECT sum(iced_qty)::float / sum(drink_qty) AS hot FROM mart.weather_effect "
                        "WHERE outlet_code = 'ALL' AND left(temp_band, 1) = '5'").hot.iloc[0]
        cool = lib.query("SELECT sum(iced_qty)::float / sum(drink_qty) AS cool FROM mart.weather_effect "
                         "WHERE outlet_code = 'ALL' AND left(temp_band, 1) = '1'").cool.iloc[0]
        r, nr = we[we.is_raining].iloc[0], we[~we.is_raining].iloc[0]
        recs.append(("🌧️ Marketing", "Aktifkan **promo delivery** (GoFood/GrabFood) ketika prakiraan cuaca hujan.",
                     f"Porsi delivery saat hujan {lib.pct(r.dlv / r.trx)} vs {lib.pct(nr.dlv / nr.trx)} saat tidak hujan."))
        recs.append(("🧊 Purchasing", "Naikkan stok **es batu, susu, dan gelas dingin** pada hari dengan prakiraan suhu ≥ 32°C.",
                     f"Porsi minuman dingin {lib.pct(hot)} pada suhu ≥ 32°C vs {lib.pct(cool)} pada suhu < 26°C."))
    except (lib.AccessDenied, IndexError):
        pass
    try:
        cv = lib.query("SELECT outlet_code, sum(review_count) n, sum(c_rasa) rasa, sum(c_harga) harga, "
                       "sum(c_pelayanan) pelayanan, sum(c_kecepatan) kecepatan, sum(c_suasana) suasana, "
                       "sum(c_kebersihan) kebersihan FROM mart.customer_voice GROUP BY 1")
        act = {"kecepatan": "percepat layanan pada jam sibuk (lihat rekomendasi barista)",
               "kebersihan": "jadwalkan pembersihan meja & toilet per jam dan audit kebersihan mingguan",
               "harga": "uji paket hemat / harga bundling untuk segmen yang sensitif harga",
               "rasa": "standardisasi resep & kalibrasi alat", "pelayanan": "pelatihan layanan pelanggan",
               "suasana": "evaluasi kenyamanan ruang (AC, musik, tempat duduk)"}
        for row in cv.itertuples():
            rates = {a: getattr(row, a) / row.n for a in act}
            a, v = max(rates.items(), key=lambda kv: kv[1])
            others = cv[cv.outlet_code != row.outlet_code]
            other_rate = others[a].sum() / others.n.sum() if len(others) else None
            if v >= 0.10:
                recs.append(("💬 Customer Experience", f"**{lib.outlet_name(row.outlet_code)}**: {act[a]}.",
                             f"{lib.pct(v)} ulasan mengeluhkan **{a}**"
                             + (f" (gerai lain: {lib.pct(other_rate)})." if other_rate is not None else ".")))
    except lib.AccessDenied:
        pass
    try:
        me = lib.query("SELECT display_name, category, menu_class, qty FROM mart.menu_engineering "
                       "WHERE outlet_code = 'ALL' AND menu_class IN ('Puzzle', 'Dog') ORDER BY menu_class, qty")
        pz = me[me.menu_class == "Puzzle"].display_name.tolist()
        dg = me[me.menu_class == "Dog"].display_name.tolist()
        if pz:
            recs.append(("🍽️ Menu", f"Promosikan menu Puzzle: **{', '.join(pz[:4])}**.",
                         "Kontribusi per unit di atas rata-rata kategori tetapi kurang laku."))
        if dg:
            recs.append(("🍽️ Menu", f"Evaluasi menu Dog: **{', '.join(dg[:4])}**.",
                         "Kurang laku dan kontribusi per unit di bawah rata-rata kategori."))
    except lib.AccessDenied:
        pass
    if "forecast_total" in st.session_state:
        o, tot, rain, temp = st.session_state["forecast_total"]
        recs.append(("📈 Perencanaan", f"Siapkan bahan baku untuk perkiraan pendapatan **{lib.rp(tot)}** "
                     f"di {lib.outlet_name(o)} selama 7 hari ke depan.",
                     f"Prediksi regresi linear dengan asumsi suhu {temp}°C dan hujan {rain} jam/hari (tab Prediksi)."))

    if not recs:
        st.warning(f"🔒 Persona **{lib.role_label()}** tidak memiliki akses ke data yang diperlukan untuk rekomendasi.")
    for area, what, why in recs:
        with st.container(border=True):
            st.markdown(f"**{area}** — {what}")
            st.caption(f"Bukti: {why}")
