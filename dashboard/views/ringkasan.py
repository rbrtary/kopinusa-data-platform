import datetime as dt

import pandas as pd
import plotly.express as px
import streamlit as st

import lib

lib.page_header("📊 Ringkasan Eksekutif", "BQ2 · Gerai dan kanal mana yang tumbuh atau turun?", "Deskriptif")

with lib.guarded("KPI harian per gerai (mart.daily_outlet_kpi)"):
    end_default = lib.batch_end_date(lib.role())
    kpi = lib.query("SELECT * FROM mart.daily_outlet_kpi ORDER BY full_date")
    if kpi.empty:
        st.info("Belum ada data.")
        st.stop()
    kpi["full_date"] = pd.to_datetime(kpi.full_date)
    dmin, dmax = kpi.full_date.min().date(), kpi.full_date.max().date()

    f1, f2 = st.columns([2, 3])
    rng = f1.date_input("Periode", (dmin, end_default or dmax), min_value=dmin, max_value=dmax, format="DD/MM/YYYY")
    outlets = sorted(kpi.outlet_code.unique())
    sel = f2.multiselect("Gerai", outlets, default=outlets, format_func=lib.outlet_name)
    if not isinstance(rng, tuple) or len(rng) != 2 or not sel:
        st.stop()
    start, end = pd.Timestamp(rng[0]), pd.Timestamp(rng[1])
    cur = kpi[(kpi.full_date.between(start, end)) & kpi.outlet_code.isin(sel)]
    span = (end - start).days + 1
    prev = kpi[(kpi.full_date.between(start - pd.Timedelta(days=span), start - pd.Timedelta(days=1)))
               & kpi.outlet_code.isin(sel)]

    def agg(d):
        trx = d.trx_count.sum()
        return dict(gross=d.gross_revenue.sum(), net=d.net_revenue.sum(), trx=trx,
                    aov=d.gross_revenue.sum() / trx if trx else None,
                    dlv=d.delivery_trx.sum() / trx if trx else None,
                    rating=(d.avg_rating * d.review_count).sum() / d.review_count.sum() if d.review_count.sum() else None)

    a, b = agg(cur), agg(prev) if len(prev) else None

    def delta(k, fmt=None):
        if not b or not b[k] or a[k] is None:
            return None
        return f"{(a[k] / b[k] - 1) * 100:+.1f}% vs {span} hari sebelumnya"

    m = st.columns(3) + st.columns(3)
    m[0].metric("Pendapatan kotor", lib.rp(a["gross"]), delta("gross"))
    m[1].metric("Pendapatan bersih", lib.rp(a["net"]), delta("net"), help="Kotor − diskon − komisi platform 20%")
    m[2].metric("Transaksi", lib.num(a["trx"]), delta("trx"))
    m[3].metric("Rata-rata nilai transaksi", lib.rp(a["aov"], short=False), delta("aov"))
    m[4].metric("Porsi delivery", lib.pct(a["dlv"]))
    m[5].metric("Rating ulasan", lib.num(a["rating"], 2) + " ★" if a["rating"] else "–")
    st.caption(f"Periode {start:%d-%m-%Y} s.d. {end:%d-%m-%Y} ({span} hari). Pembanding: {span} hari sebelumnya"
               + ("." if len(prev) else " (tidak tersedia)."))

    st.subheader("Tren pendapatan mingguan per gerai")
    wk = (cur.assign(minggu=cur.full_date.dt.to_period("W-SUN").dt.start_time)
          .groupby(["minggu", "outlet_code"], as_index=False).agg(gross_revenue=("gross_revenue", "sum"),
                                                                  hari=("full_date", "nunique")))
    wk = wk[wk.hari == 7]                             # hanya minggu penuh (awal/akhir periode bisa terpotong)
    fig = px.line(wk, x="minggu", y="gross_revenue", color="outlet_code", markers=True,
                  color_discrete_map=lib.OUTLET_COLORS, labels={"minggu": "Minggu", "gross_revenue": "Pendapatan kotor (Rp)",
                                                               "outlet_code": "Gerai"})
    st.plotly_chart(lib.style_fig(fig), use_container_width=True)
    st.caption("Hanya minggu penuh (Senin–Minggu) yang ditampilkan, agar minggu yang terpotong di awal atau akhir "
               "periode tidak terlihat seperti penurunan.")

    st.subheader("Perbandingan gerai")
    half = start + (end - start) / 2
    rows = []
    for o in sel:
        d = cur[cur.outlet_code == o]
        if d.empty:
            continue
        first, second = d[d.full_date < half].gross_revenue.sum(), d[d.full_date >= half].gross_revenue.sum()
        n1, n2 = (d.full_date < half).sum(), (d.full_date >= half).sum()
        growth = (second / n2) / (first / n1) - 1 if n1 and n2 and first else None
        trx = d.trx_count.sum()
        rows.append({"Gerai": lib.outlet_name(o), "Pendapatan kotor": d.gross_revenue.sum(), "Transaksi": trx,
                     "Rata-rata/transaksi": d.gross_revenue.sum() / trx if trx else None,
                     "Tumbuh (paruh 2 vs 1)": growth * 100 if growth is not None else None,
                     "Porsi delivery": d.delivery_trx.sum() / trx * 100 if trx else None,
                     "Tunggu (menit)": (d.avg_wait_min * d.trx_count).sum() / d[d.avg_wait_min.notna()].trx_count.sum()
                     if d.avg_wait_min.notna().any() else None,
                     "Rating": (d.avg_rating * d.review_count).sum() / d.review_count.sum() if d.review_count.sum() else None})
    tbl = pd.DataFrame(rows).sort_values("Pendapatan kotor", ascending=False)
    st.dataframe(lib.styled(tbl, money=["Pendapatan kotor", "Rata-rata/transaksi"], ints=["Transaksi"],
                            signed_pct={"Tumbuh (paruh 2 vs 1)": 1}, pct={"Porsi delivery": 1},
                            dec={"Tunggu (menit)": 2, "Rating": 2}),
                 hide_index=True, use_container_width=True)
    st.caption("Tunggu (menit) kosong (–) untuk gerai kasir lama: sistemnya tidak mencatat waktu pesanan disajikan.")
    if len(tbl) > 1 and tbl["Tumbuh (paruh 2 vs 1)"].notna().any():
        g = tbl.dropna(subset=["Tumbuh (paruh 2 vs 1)"]).sort_values("Tumbuh (paruh 2 vs 1)")
        gr = lambda v: lib.signed(v, lambda a: lib.num(a, 1) + "%")  # noqa: E731
        st.info(f"📈 Pertumbuhan rata-rata harian tertinggi: **{g.iloc[-1].Gerai}** "
                f"({gr(g.iloc[-1]['Tumbuh (paruh 2 vs 1)'])}). "
                f"Terendah: **{g.iloc[0].Gerai}** ({gr(g.iloc[0]['Tumbuh (paruh 2 vs 1)'])}). "
                "Pertumbuhan membandingkan rata-rata pendapatan harian paruh kedua periode dengan paruh pertama.")

st.subheader("Pendapatan per kanal")
with lib.guarded("pendapatan per kanal (mart.revenue_by_channel)"):
    ch = lib.query("SELECT month, outlet_code, channel_name, channel_group, trx_count, gross_revenue, "
                   "discount, commission, net_revenue FROM mart.revenue_by_channel")
    ch["month"] = pd.to_datetime(ch.month)
    try:
        ch = ch[ch.month.between(start.to_period("M").start_time, end) & ch.outlet_code.isin(sel)]
    except NameError:
        pass
    by = ch.groupby(["month", "channel_name"], as_index=False)[["gross_revenue", "net_revenue", "commission"]].sum()
    fig = px.bar(by, x="month", y="gross_revenue", color="channel_name", barmode="stack",
                 labels={"month": "Bulan", "gross_revenue": "Pendapatan kotor (Rp)", "channel_name": "Kanal"},
                 color_discrete_map=lib.CHANNEL_COLORS,
                 category_orders={"channel_name": list(lib.CHANNEL_COLORS)})
    st.plotly_chart(lib.style_fig(fig, 360), use_container_width=True)
    tot = ch.groupby("channel_name", as_index=False)[["trx_count", "gross_revenue", "commission", "net_revenue"]].sum()
    tot = tot.sort_values("gross_revenue", ascending=False)
    st.dataframe(lib.styled(tot.rename(columns={"channel_name": "Kanal", "trx_count": "Transaksi",
                                                "gross_revenue": "Kotor", "commission": "Komisi",
                                                "net_revenue": "Bersih"}),
                            ints=["Transaksi"], money_short=["Kotor", "Komisi", "Bersih"]),
                 hide_index=True, use_container_width=True)
    kom = tot.commission.sum()
    if kom:
        st.caption(f"Komisi platform pesan-antar pada periode ini: **{lib.rp(kom)}** "
                   f"({kom / tot.gross_revenue.sum() * 100:.1f}% dari pendapatan kotor).")
