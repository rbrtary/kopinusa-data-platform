import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

import lib

lib.page_header("✅ Kualitas Data", "BQ8 · Seberapa andal data yang dipakai untuk keputusan?", "Tata kelola")
st.caption("Setiap run batch mengukur 20 aturan kualitas pada 6 dimensi, dua kali: **raw** (data mentah dari sumber) "
           "dan **clean** (setelah dibersihkan, MDM, dan karantina). Hasilnya dicatat di `gov.dq_result`.")

DIMS = ["Completeness", "Validity", "Accuracy", "Consistency", "Uniqueness", "Timeliness"]

with lib.guarded("hasil kualitas data (gov.dq_result)"):
    runs = lib.query("SELECT run_id, started_at, finished_at, status FROM gov.etl_run "
                     "WHERE pipeline LIKE 'kopinusa_daily_batch%%' AND status = 'SUCCESS' ORDER BY run_id DESC LIMIT 30")
    if runs.empty:
        st.info("Belum ada run batch yang sukses. Jalankan `docker compose run --rm etl` terlebih dahulu.")
        st.stop()
    runs["label"] = runs.apply(lambda r: f"run #{r.run_id} · "
                               f"{pd.Timestamp(r.started_at).tz_convert(lib.TZ):%d-%m-%Y %H:%M} WIB", axis=1)
    run_id = st.selectbox("Run batch", runs.run_id, format_func=dict(zip(runs.run_id, runs.label)).get)

    dq = lib.query("SELECT r.rule_id, q.dimension, q.description, q.threshold, q.critical, q.action, r.source, "
                   "r.stage, r.checked, r.passed, r.score, r.passed_threshold "
                   "FROM gov.dq_result r JOIN gov.dq_rule q USING (rule_id) WHERE r.run_id = %s", (int(run_id),))
    rt = lib.query("SELECT r.run_id, e.started_at, r.checked, r.passed, r.score, r.passed_threshold "
                   "FROM gov.dq_result r JOIN gov.etl_run e USING (run_id) "
                   "WHERE r.rule_id = 'T01' ORDER BY r.run_id DESC LIMIT 1")

    raw = dq[dq.stage == "raw"].set_index(["rule_id", "source"])
    clean = dq[dq.stage == "clean"].set_index(["rule_id", "source"])
    t = clean[["dimension", "description", "threshold", "critical", "action", "checked", "passed", "score",
               "passed_threshold"]].join(raw[["score"]].rename(columns={"score": "raw_score"})).reset_index()
    if not rt.empty:
        r0 = rt.iloc[0]
        t.loc[len(t)] = pd.Series({
            "rule_id": "T01", "source": "RT", "dimension": "Timeliness",
            "description": f"latensi commit -> DW <= 1 detik (cek realtime run #{int(r0.run_id)})", "threshold": 99.0,
            "critical": False, "action": "alert", "checked": r0.checked, "passed": r0.passed, "score": r0.score,
            "passed_threshold": bool(r0.passed_threshold), "raw_score": float("nan")})

    n_rule = t.rule_id.nunique()
    ok_rule = t.groupby("rule_id").passed_threshold.all().sum()
    crit_fail = t[(t.critical) & (~t.passed_threshold)]
    m = st.columns(4)
    m[0].metric("Aturan lulus ambang (clean)", f"{ok_rule} / {n_rule}")
    m[1].metric("Rata-rata skor raw", lib.num(t.raw_score.mean(), 2) + "%")
    m[2].metric("Rata-rata skor clean", lib.num(t.score.mean(), 2) + "%",
                f"{t.score.mean() - t.raw_score.mean():+.2f} poin", delta_color="normal")
    m[3].metric("Aturan kritis gagal", len(crit_fail), help="Aturan kritis yang gagal menghentikan run (status FAILED)")

    # ---- per dimensi: raw vs clean
    dim = t.groupby("dimension").agg(raw=("raw_score", "mean"), clean=("score", "mean")).reindex(DIMS).reset_index()
    fig = go.Figure()
    fig.add_trace(go.Bar(x=dim.dimension, y=dim.raw, name="Raw (sebelum)", marker_color="#E9C46A",
                         text=dim.raw.map(lambda v: "" if pd.isna(v) else f"{v:.1f}"), textposition="outside"))
    fig.add_trace(go.Bar(x=dim.dimension, y=dim.clean, name="Clean (sesudah)", marker_color="#2A9D8F",
                         text=dim.clean.map(lambda v: "" if pd.isna(v) else f"{v:.1f}"), textposition="outside"))
    fig.update_layout(barmode="group", yaxis=dict(title="Skor rata-rata (%)", range=[0, 110]),
                      title="Skor kualitas per dimensi")
    st.plotly_chart(lib.style_fig(fig, 360), use_container_width=True)

    # ---- tabel rinci
    st.subheader("Scorecard per aturan")
    show = t.sort_values(["dimension", "rule_id", "source"]).assign(
        status=lambda x: x.passed_threshold.map({True: "✅ lulus", False: "⚠️ di bawah ambang"}),
        kritis=lambda x: x.critical.map({True: "ya", False: ""}))
    st.dataframe(lib.styled(show[["rule_id", "dimension", "source", "description", "raw_score", "score", "threshold",
                                  "status", "kritis", "checked", "passed", "action"]].rename(columns={
        "rule_id": "Aturan", "dimension": "Dimensi", "source": "Sumber", "description": "Deskripsi",
        "raw_score": "Skor raw", "score": "Skor clean", "threshold": "Ambang", "status": "Status",
        "kritis": "Kritis", "checked": "Diperiksa", "passed": "Lolos", "action": "Tindakan bila gagal"}),
        ints=["Diperiksa", "Lolos"], dec={"Skor raw": 2, "Ambang": 0}),
        hide_index=True, use_container_width=True, height=420,
        column_config={"Skor clean": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%.2f")})

    gap = t[t.raw_score.notna()].assign(naik=lambda x: x.score - x.raw_score).sort_values("naik", ascending=False)
    top = gap.head(3)
    st.info("Perbaikan terbesar oleh pipeline: " + " · ".join(
        f"**{r.rule_id} {r.source}** ({r.description}) {r.raw_score:.1f}% → {r.score:.1f}%" for r in top.itertuples()))
    below = t[~t.passed_threshold]
    for r in below.itertuples():
        if r.rule_id == "T02":
            st.warning(f"**T02 (Timeliness)**: hanya {int(r.passed)} dari {int(r.checked)} gerai yang datanya sampai hari "
                       "bisnis terakhir (lihat tabel kelengkapan di bawah). Ini temuan yang **benar**, bukan bug: "
                       "gerai kasir lama hanya mengirim ekspor Excel secara berkala, sedangkan gerai POS modern terus "
                       "terisi lewat jalur realtime. Aturan ini tidak kritis sehingga run tetap sukses, tetapi "
                       "pengguna diberi tahu bahwa data hari-hari terakhir belum lengkap untuk semua gerai.")
        else:
            st.warning(f"**{r.rule_id} {r.source}** di bawah ambang: {r.score:.2f}% (ambang {r.threshold:.0f}%).")

with lib.guarded("kelengkapan data per gerai (mart.daily_outlet_kpi)"):
    last = lib.query("SELECT outlet_code, max(full_date) AS data_sampai, count(*) AS hari FROM mart.daily_outlet_kpi "
                     "GROUP BY 1 ORDER BY 1")
    if not last.empty:
        st.subheader("Kelengkapan data per gerai (dasar aturan T02)")
        last["Gerai"] = last.outlet_code.map(lib.outlet_name)
        last["Sumber"] = last.outlet_code.map(lambda c: "Ekspor Excel (kasir lama)" if c in lib.LEGACY else "POS modern")
        st.dataframe(last[["Gerai", "Sumber", "data_sampai", "hari"]].rename(
            columns={"data_sampai": "Data sampai", "hari": "Jumlah hari"}), hide_index=True, use_container_width=True)

st.subheader("Karantina & antrean master data")
st.caption("Baris yang gagal aturan kritis tidak dibuang diam-diam, tetapi dipindah ke karantina beserta alasannya "
           "agar bisa ditelusuri dan diperbaiki di sumber. Hanya Data Steward yang boleh melihat isinya karena "
           "payload karantina bisa berisi data mentah.")
with lib.guarded("log karantina (gov.quarantine_log)"):
    rid = int(globals().get("run_id") or 0)
    q = lib.query("SELECT source, rule_id, count(*) AS baris, min(reason) AS contoh_alasan FROM gov.quarantine_log "
                  "WHERE run_id = %s OR source = 'RT' GROUP BY 1, 2 ORDER BY 3 DESC", (rid,))
    c1, c2 = st.columns([2, 3])
    if q.empty:
        c1.success("Karantina kosong.")
    else:
        fig = px.bar(q, x="baris", y=q.source + " · " + q.rule_id, orientation="h", color="source",
                     labels={"x": "Baris dikarantina", "y": ""}, text="baris")
        fig.update_layout(showlegend=False, yaxis_title="", xaxis_title=f"Baris dikarantina (run #{rid} + realtime)")
        c1.plotly_chart(lib.style_fig(fig, 280), use_container_width=True)
        c2.dataframe(lib.styled(q.rename(columns={"source": "Sumber", "rule_id": "Aturan", "baris": "Baris",
                                                  "contoh_alasan": "Contoh alasan"}), ints=["Baris"]),
                     hide_index=True, use_container_width=True)
        c2.caption("Jumlah per sumber sama dengan kolom *Ditolak* di tab Lineage (Tata Kelola Data) untuk run yang sama.")
    mdm = lib.query("SELECT entity, alias_norm, source, best_match, score, status FROM gov.mdm_review_queue "
                    "ORDER BY status, score DESC")
    if mdm.empty:
        st.success("Antrean review MDM kosong: semua nama menu & outlet dari sumber sudah terpetakan ke master "
                   "(otomatis lewat fuzzy matching atau alias yang sudah disetujui).")
    else:
        st.markdown(f"**Antrean review MDM**: {len(mdm[mdm.status == 'PENDING'])} alias menunggu keputusan Data Steward.")
        st.dataframe(mdm, hide_index=True, use_container_width=True)
