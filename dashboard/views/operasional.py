import pandas as pd
import plotly.express as px
import streamlit as st

import lib

lib.page_header("⏱️ Operasional & Jam Sibuk",
                "BQ3 · Kapan jam sibuk tiap gerai, dan apakah waktu tunggu melewati SLA 8 menit?", "Diagnostik")

DAYS = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]

with lib.guarded("beban per jam (mart.hourly_load)"):
    hl = lib.query("SELECT * FROM mart.hourly_load")
    if hl.empty:
        st.info("Belum ada data.")
        st.stop()
    outlets = sorted(hl.outlet_code.unique())
    default = outlets.index("SMG02") if "SMG02" in outlets else 0
    o = st.selectbox("Gerai", outlets, index=default, format_func=lib.outlet_name)
    d = hl[hl.outlet_code == o].copy()
    d["day_name"] = d.day_name.astype("category").cat.set_categories(DAYS)
    d = d.sort_values(["day_of_week", "hour_key"])

    peak = d.loc[d.avg_trx_per_day.idxmax()]
    m = st.columns(4)
    m[0].metric("Jam tersibuk", f"{peak.day_name} {peak.hour_label}", f"{lib.num(peak.avg_trx_per_day, 1)} transaksi/jam",
                delta_color="off")
    m[1].metric("Rata-rata transaksi per hari", lib.num(d.trx_total.sum() / d.groupby("day_of_week").n_days.first().sum(), 0))
    if d.avg_wait_min.notna().any():
        w = (d.avg_wait_min * d.trx_total).sum() / d[d.avg_wait_min.notna()].trx_total.sum()
        over = (d.pct_over_sla * d.trx_total).sum() / d[d.pct_over_sla.notna()].trx_total.sum()
        m[2].metric("Rata-rata waktu tunggu", f"{lib.num(w, 2)} menit")
        m[3].metric("Transaksi lewat SLA 8 menit", lib.pct(over))
    else:
        m[2].metric("Waktu tunggu", "tidak tercatat")
        m[3].caption("Gerai ini memakai kasir lama yang tidak mencatat waktu pesanan disajikan.")

    c1, c2 = st.columns(2)
    hm = d.pivot_table(index="day_name", columns="hour_label", values="avg_trx_per_day", observed=False)
    fig = px.imshow(hm, aspect="auto", color_continuous_scale="YlOrBr", text_auto=".0f",
                    labels={"x": "Jam", "y": "Hari", "color": "Transaksi/jam"})
    fig.update_layout(title="Rata-rata transaksi per jam")
    c1.plotly_chart(lib.style_fig(fig, 360), use_container_width=True)
    if d.pct_over_sla.notna().any():
        hs = d.pivot_table(index="day_name", columns="hour_label", values="pct_over_sla", observed=False) * 100
        fig = px.imshow(hs, aspect="auto", color_continuous_scale="Reds", text_auto=".0f", zmin=0, zmax=70,
                        labels={"x": "Jam", "y": "Hari", "color": "% lewat SLA"})
        fig.update_layout(title="% transaksi dengan waktu tunggu > 8 menit")
        c2.plotly_chart(lib.style_fig(fig, 360), use_container_width=True)
    else:
        c2.info("Data waktu tunggu tidak tersedia untuk gerai kasir lama, sehingga SLA tidak dapat diukur. "
                "Ini salah satu alasan bisnis untuk memigrasi gerai ini ke POS modern.")

    st.subheader("Rekomendasi jadwal barista")
    bad = d[d.pct_over_sla >= 0.30].sort_values("pct_over_sla", ascending=False)
    if bad.empty:
        st.success("Tidak ada slot jam dengan pelanggaran SLA ≥ 30%. Jumlah barista saat ini memadai.")
    else:
        slots = bad.groupby("hour_label").agg(hari=("day_name", lambda s: ", ".join(map(str, s))),
                                              lewat=("pct_over_sla", "max"), tunggu=("avg_wait_min", "max"),
                                              trx=("avg_trx_per_day", "max")).reset_index().sort_values("hour_label")
        st.warning(f"**{len(bad)} slot jam** di {lib.outlet_name(o)} melewati SLA pada ≥ 30% transaksi. "
                   f"Tambahkan 1 barista pada jam **{', '.join(slots.hour_label)}**, terutama hari "
                   f"**{bad.iloc[0].day_name}** pukul **{bad.iloc[0].hour_label}** "
                   f"({lib.pct(bad.iloc[0].pct_over_sla)} transaksi lewat SLA, rata-rata tunggu "
                   f"{lib.num(bad.iloc[0].avg_wait_min, 2)} menit).")
        st.dataframe(lib.styled(slots.rename(columns={"hour_label": "Jam", "hari": "Hari bermasalah",
                                                      "lewat": "Maks % lewat SLA", "tunggu": "Maks tunggu (menit)",
                                                      "trx": "Maks transaksi/jam"})
                                .assign(**{"Maks % lewat SLA": lambda x: x["Maks % lewat SLA"] * 100}),
                                pct={"Maks % lewat SLA": 1}, dec={"Maks tunggu (menit)": 2, "Maks transaksi/jam": 1}),
                     hide_index=True, use_container_width=True)

    st.subheader("Perbandingan antargerai")
    rows = []
    for code, x in hl.groupby("outlet_code"):
        has_wait = x.avg_wait_min.notna().any()
        rows.append({"Gerai": lib.outlet_name(code),
                     "Jam tersibuk": x.loc[x.avg_trx_per_day.idxmax(), "hour_label"],
                     "Rata-rata tunggu (menit)": (x.avg_wait_min * x.trx_total).sum()
                     / x[x.avg_wait_min.notna()].trx_total.sum() if has_wait else None,
                     "% lewat SLA": (x.pct_over_sla * x.trx_total).sum()
                     / x[x.pct_over_sla.notna()].trx_total.sum() * 100 if has_wait else None})
    st.dataframe(lib.styled(pd.DataFrame(rows), dec={"Rata-rata tunggu (menit)": 2}, pct={"% lewat SLA": 1}),
                 hide_index=True, use_container_width=True)
    st.caption("– = gerai kasir lama, waktu tunggu tidak tercatat.")
