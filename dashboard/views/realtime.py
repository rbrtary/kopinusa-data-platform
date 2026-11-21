import pandas as pd
import plotly.express as px
import streamlit as st

import lib

lib.page_header("⚡ Monitoring Realtime", "BQ1 · Berapa penjualan hari ini per gerai, saat ini juga?", "Deskriptif (live)")
st.caption("Jalur speed layer: transaksi POS modern → trigger + outbox → LISTEN/NOTIFY → rt-processor → Data Warehouse. "
           "Gerai SLO02 dan YGY01 masih memakai kasir lama (Excel) sehingga datanya baru masuk lewat jalur batch.")

auto = st.toggle("Segarkan otomatis tiap 3 detik", value=True)


@st.fragment(run_every=3 if auto else None)
def live():
    now = pd.Timestamp.now(tz=lib.TZ)
    st.caption(f"Terakhir diperbarui: {now:%d-%m-%Y %H:%M:%S} WIB")

    with lib.guarded("KPI hari ini (rt.v_kpi_today)"):
        k = lib.query("SELECT * FROM rt.v_kpi_today ORDER BY outlet_code", cache=False)
        tot_trx, tot_rev = int(k.trx_count.sum()), k.revenue.sum()
        top = st.columns(3)
        top[0].metric("Transaksi hari ini", lib.num(tot_trx))
        top[1].metric("Pendapatan hari ini", lib.rp(tot_rev, short=False))
        top[2].metric("Gerai aktif (ada transaksi)", f"{int((k.trx_count > 0).sum())} dari {len(k)}")
        cols = st.columns(len(k)) if len(k) else []
        for c, r in zip(cols, k.itertuples()):
            last = (pd.Timestamp(r.last_trx_at).tz_convert(lib.TZ).strftime("%H:%M:%S")
                    if pd.notna(r.last_trx_at) else "–")
            c.metric(lib.outlet_name(r.outlet_code), lib.rp(r.revenue), f"{int(r.trx_count)} transaksi", delta_color="off")
            if r.outlet_code in lib.LEGACY:
                c.caption("kasir lama · masuk lewat batch")
            else:
                c.caption(f"tunggu {lib.num(r.avg_wait_min, 1)} mnt · terakhir {last}")

    c1, c2 = st.columns([3, 2])
    with c1:
        with lib.guarded("transaksi per menit (dw.fact_transaction)"):
            pm = lib.query(
                "SELECT date_trunc('minute', f.trx_ts) AS menit, o.outlet_code, count(*) AS transaksi "
                "FROM dw.fact_transaction f JOIN dw.dim_outlet o USING (outlet_key) "
                "WHERE f.trx_ts >= now() - interval '60 minutes' GROUP BY 1, 2 ORDER BY 1", cache=False)
            st.markdown("**Transaksi per menit (60 menit terakhir)**")
            if pm.empty:
                st.info("Belum ada transaksi dalam 60 menit terakhir. Simulator kasir hanya bertransaksi saat gerai buka "
                        "(07.00–23.00 WIB).")
            else:
                pm["menit"] = pd.to_datetime(pm.menit, utc=True).dt.tz_convert(lib.TZ)
                fig = px.bar(pm, x="menit", y="transaksi", color="outlet_code", color_discrete_map=lib.OUTLET_COLORS,
                             labels={"menit": "Waktu (WIB)", "transaksi": "Transaksi", "outlet_code": "Gerai"})
                st.plotly_chart(lib.style_fig(fig, 320), use_container_width=True)
    with c2:
        with lib.guarded("log latensi realtime (rt.event_log)"):
            ev = lib.query("SELECT received_at, trx_id, outlet_code, latency_ms, e2e_ms, via, status "
                           "FROM rt.event_log ORDER BY event_id DESC LIMIT 200", cache=False)
            st.markdown("**Kinerja jalur realtime (200 event terakhir)**")
            if ev.empty:
                st.info("Belum ada event.")
            else:
                notify = ev[ev.via == "notify"]
                m = st.columns(3)
                m[0].metric("Median latensi (NOTIFY)", f"{lib.num(notify.latency_ms.median(), 2)} ms",
                            help="commit di POS → diterima processor, hanya event yang datang lewat LISTEN/NOTIFY")
                m[1].metric("p95 ujung-ke-ujung (NOTIFY)", f"{lib.num(notify.e2e_ms.quantile(.95), 2)} ms",
                            help="commit di POS → tersimpan di Data Warehouse")
                m[2].metric("Ditolak validasi", int((ev.status == "REJECTED").sum()))
                ev["received_at"] = pd.to_datetime(ev.received_at, utc=True).dt.tz_convert(lib.TZ).dt.strftime("%H:%M:%S")
                st.dataframe(lib.styled(ev.head(8).rename(columns={
                    "received_at": "Diterima", "trx_id": "Transaksi", "outlet_code": "Gerai", "latency_ms": "Latensi (ms)",
                    "e2e_ms": "E2E (ms)", "via": "Via", "status": "Status"}), dec={"Latensi (ms)": 2, "E2E (ms)": 2}),
                    hide_index=True, use_container_width=True)
                if (ev.via != "notify").any():
                    st.caption("Event `via = catchup` diambil dari outbox setelah processor menyala kembali; latensinya "
                               "mencerminkan lama processor mati, bukan kinerja jalur realtime, sehingga tidak "
                               "dihitung dalam median.")

    with lib.guarded("peringatan realtime (rt.alert)"):
        al = lib.query("SELECT raised_at, outlet_code, alert_type, severity, message FROM rt.alert "
                       "WHERE raised_at >= now() - interval '1 day' ORDER BY alert_id DESC LIMIT 6", cache=False)
        st.markdown("**Peringatan 24 jam terakhir**")
        if al.empty:
            st.success("Tidak ada peringatan.")
        else:
            al["raised_at"] = pd.to_datetime(al.raised_at, utc=True).dt.tz_convert(lib.TZ).dt.strftime("%d-%m %H:%M:%S")
            st.dataframe(al.rename(columns={"raised_at": "Waktu", "outlet_code": "Gerai", "alert_type": "Jenis",
                                            "severity": "Tingkat", "message": "Pesan"}),
                         hide_index=True, use_container_width=True)


live()
