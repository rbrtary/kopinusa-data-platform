import datetime as dt

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import lib

lib.page_header("🛡️ Tata Kelola Data", "Komponen F · siapa boleh melihat apa, dari mana datanya, dan apa yang tercatat?",
                "Governance (People · Policy · Technology)")

tabs = st.tabs(["📚 Katalog", "🔗 Lineage", "🔐 Akses & RLS", "🕶️ Privasi", "🗓️ Retensi", "🧾 Audit"])

# ------------------------------------------------------------------ 1. katalog
with tabs[0], lib.guarded("katalog metadata (gov.data_catalog)"):
    st.markdown("**Domain data & penanggung jawab** (People): *owner* memutuskan akses, *steward* menjaga definisi "
                "dan kualitas, *custodian* menjalankan sistem.")
    dom = lib.query("SELECT domain_code, domain_name, data_owner, data_steward, data_custodian, description "
                    "FROM gov.data_domain ORDER BY 1")
    st.dataframe(dom.rename(columns={"domain_code": "Kode", "domain_name": "Domain", "data_owner": "Data owner",
                                     "data_steward": "Data steward", "data_custodian": "Data custodian",
                                     "description": "Cakupan"}), hide_index=True, use_container_width=True)

    cat = lib.query("SELECT schema_name, object_name, object_type, domain_code, layer, classification, grain, "
                    "source_lineage, refresh_frequency, retention_policy, description FROM gov.data_catalog "
                    "ORDER BY schema_name, object_name").fillna("")
    c1, c2, c3 = st.columns(3)
    c1.metric("Objek terdaftar di katalog", len(cat))
    c2.metric("Objek berklasifikasi PII / Rahasia", int(cat.classification.isin(["PII", "Rahasia"]).sum()))
    layers = c3.multiselect("Filter lapisan", sorted(cat.layer.unique()))
    show = cat[cat.layer.isin(layers)] if layers else cat
    st.dataframe(show.rename(columns={"schema_name": "Skema", "object_name": "Objek", "object_type": "Jenis",
                                      "domain_code": "Domain", "layer": "Lapisan", "classification": "Klasifikasi",
                                      "grain": "Grain", "source_lineage": "Asal data", "refresh_frequency": "Refresh",
                                      "retention_policy": "Retensi", "description": "Deskripsi"}),
                 hide_index=True, use_container_width=True, height=360)

    st.markdown("**Katalog kolom** — dibangun otomatis dari kamus sistem PostgreSQL (`gov.v_column_catalog`), "
                "sehingga tidak pernah tertinggal dari struktur tabel yang sebenarnya.")
    cols = lib.query("SELECT schema_name, object_name, column_name, data_type, classification, protection, description "
                     "FROM gov.v_column_catalog ORDER BY schema_name, object_name, ordinal").fillna("")
    f1, f2 = st.columns([1, 2])
    only = f1.toggle("Hanya kolom PII / Rahasia", value=True)
    kw = f2.text_input("Cari kolom atau tabel", placeholder="mis. phone, fact_review")
    cc = cols[cols.classification.isin(["PII", "Rahasia"])] if only else cols
    if kw:
        cc = cc[cc.column_name.str.contains(kw, case=False) | cc.object_name.str.contains(kw, case=False)]
    st.dataframe(cc.rename(columns={"schema_name": "Skema", "object_name": "Objek", "column_name": "Kolom",
                                    "data_type": "Tipe", "classification": "Klasifikasi", "protection": "Perlindungan",
                                    "description": "Deskripsi"}), hide_index=True, use_container_width=True, height=320)
    st.caption(f"{len(cols)} kolom tercatat di {cols.object_name.nunique()} objek.")

# ------------------------------------------------------------------ 2. lineage
with tabs[1], lib.guarded("lineage ETL (gov.etl_step_log)"):
    runs = lib.query("SELECT run_id, pipeline, status, started_at, finished_at, note FROM gov.etl_run "
                     "ORDER BY run_id DESC LIMIT 20")
    batch = runs[runs.pipeline.str.startswith("kopinusa_daily_batch")]
    if batch.empty:
        st.info("Belum ada run batch.")
    else:
        rid = int(batch.run_id.iloc[0])
        steps = lib.query("SELECT step, source, target, rows_in, rows_out, rows_rejected, started_at, finished_at, note "
                          "FROM gov.etl_step_log WHERE run_id = %s ORDER BY started_at", (rid,))
        st.markdown(f"**Alur data run #{rid}** — setiap langkah pipeline mencatat sumber → target dan jumlah barisnya, "
                    "sehingga angka di dashboard bisa ditelusuri balik sampai ke sistem sumber.")
        flow = steps.dropna(subset=["source", "target"]).copy()
        flow = flow[flow.rows_out.fillna(0) > 0]
        nodes = list(dict.fromkeys(list(flow.source) + list(flow.target)))
        idx = {n: i for i, n in enumerate(nodes)}
        fig = go.Figure(go.Sankey(
            node=dict(label=nodes, pad=18, thickness=14, color="#D4A373"),
            textfont=dict(size=11, color="#1F1A17", shadow="none"),
            link=dict(source=flow.source.map(idx), target=flow.target.map(idx), value=flow.rows_out.astype(float),
                      label=flow.step, color="rgba(111,78,55,0.25)")))
        st.plotly_chart(lib.style_fig(fig, 460), use_container_width=True)
        steps["durasi_s"] = (pd.to_datetime(steps.finished_at) - pd.to_datetime(steps.started_at)).dt.total_seconds()
        tb = steps[["step", "source", "target", "rows_in", "rows_out", "rows_rejected", "durasi_s", "note"]].rename(
            columns={"step": "Langkah", "source": "Sumber", "target": "Target", "rows_in": "Baris masuk",
                     "rows_out": "Baris keluar", "rows_rejected": "Ditolak", "durasi_s": "Durasi (detik)",
                     "note": "Catatan"}).assign(Catatan=lambda x: x.Catatan.fillna(""))
        st.dataframe(lib.styled(tb, ints=["Baris masuk", "Baris keluar", "Ditolak"], dec={"Durasi (detik)": 1}),
                     hide_index=True, use_container_width=True)
    st.markdown("**Riwayat run** (batch & cek realtime)")

    def pemicu(row) -> str:
        """Siapa yang memicu run (dicatat batch di gov.etl_run.note sebagai 'pemicu: ...')."""
        note = row.note or ""
        if note.startswith("pemicu: airflow:scheduled__"):
            return "Airflow · terjadwal"
        if note.startswith("pemicu: airflow:"):
            return "Airflow · manual (Trigger)"
        if note.startswith("pemicu: "):
            return "manual (CLI)"
        return "" if row.pipeline == "realtime_check" else "–"

    runs["pemicu"] = runs.apply(pemicu, axis=1)
    runs["durasi"] = (pd.to_datetime(runs.finished_at) - pd.to_datetime(runs.started_at)).dt.total_seconds()
    runs["mulai"] = pd.to_datetime(runs.started_at).dt.tz_convert(lib.TZ).dt.strftime("%d-%m-%Y %H:%M:%S")
    tr = runs[["run_id", "pipeline", "pemicu", "status", "mulai", "durasi", "note"]].rename(columns={
        "run_id": "Run", "pipeline": "Pipeline", "pemicu": "Dipicu oleh", "status": "Status", "mulai": "Mulai (WIB)",
        "durasi": "Durasi (detik)", "note": "Catatan"}).assign(Catatan=lambda x: x.Catatan.fillna(""))
    st.dataframe(lib.styled(tr, dec={"Durasi (detik)": 1}), hide_index=True, use_container_width=True,
                 column_config={"Catatan": st.column_config.TextColumn(width="large")})
    st.caption("*Dipicu oleh* dibaca dari `gov.etl_run.note`: Airflow menyertakan run_id DAG (mis. "
               "`airflow:scheduled__…`) saat menjalankan batch. Tanda – = run sebelum pencatatan pemicu ditambahkan.")

# ------------------------------------------------------------------ 3. akses & RLS
SIM_ROLES = [("Direktur", "kn_executive")] + [(f"Manajer {lib.OUTLETS[c]}", f"mgr_{c.lower()}") for c in lib.OUTLETS] + [
    ("Marketing & CX", "kn_marketing"), ("Keuangan", "kn_finance"), ("Data Steward", "kn_data_steward"),
    ("Auditor", "kn_auditor")]
SIM_TESTS = [
    ("Gerai", "SELECT count(DISTINCT outlet_code) FROM mart.daily_outlet_kpi"),
    ("Transaksi", "SELECT count(*) FROM dw.fact_transaction"),
    ("Pendapatan/kanal", "SELECT count(*) FROM mart.revenue_by_channel"),
    ("Pelanggan (masking)", "SELECT count(*) FROM dw.v_customer_masked"),
    ("PII mentah", "SELECT count(*) FROM secure.customer_pii"),
    ("Audit log", "SELECT count(*) FROM gov.audit_log"),
]


@st.cache_data(ttl=300, show_spinner="Menjalankan uji akses untuk setiap persona…")
def access_matrix() -> pd.DataFrame:
    out = []
    for label, r in SIM_ROLES:
        row = {"Persona": label, "Role database": r}
        for name, q in SIM_TESTS:
            try:
                v = lib.query(q, as_role=r, cache=False).iloc[0, 0]
                row[name] = f"✅ {lib.num(v)}"
            except lib.AccessDenied:
                row[name] = "🔒 ditolak"
        out.append(row)
    return pd.DataFrame(out)


with tabs[2]:
    st.markdown("Aplikasi dashboard login sebagai `kn_dashboard` (NOINHERIT, tanpa hak sendiri), lalu berganti persona "
                "dengan `SET ROLE`. Tabel di bawah menjalankan **query yang sama persis** sebagai setiap persona. "
                "Perbedaan hasilnya murni ditentukan oleh GRANT dan Row-Level Security di PostgreSQL.")
    mx = access_matrix()
    st.dataframe(mx, hide_index=True, use_container_width=True, height=36 * (len(mx) + 1) + 3)
    st.caption("Kolom diuji pada: `mart.daily_outlet_kpi` (jumlah gerai), `dw.fact_transaction`, "
               "`mart.revenue_by_channel`, `dw.v_customer_masked`, `secure.customer_pii`, `gov.audit_log`. "
               "Angka = jumlah baris yang terlihat. Manajer gerai hanya melihat 1 gerai karena kebijakan RLS "
               "`p_outlet_scope` memfilter baris dengan `gov.visible_outlet_keys(current_user)`. Gerai kasir lama "
               "tetap punya transaksi karena datanya dimuat dari ekspor Excel. PII mentah tidak bisa dibaca "
               "siapa pun; Data Steward hanya bisa melalui fungsi yang mewajibkan alasan dan tercatat di audit.")

    with lib.guarded("kebijakan akses tertulis (gov.access_policy)"):
        pol = lib.query("SELECT role_name, persona, purpose, allowed_data, row_scope, pii_access, approved_by "
                        "FROM gov.access_policy ORDER BY role_name").fillna("")
        st.markdown("**Kebijakan akses tertulis** (Policy)")
        st.dataframe(pol.rename(columns={"role_name": "Role", "persona": "Persona", "purpose": "Tujuan",
                                         "allowed_data": "Data yang boleh", "row_scope": "Cakupan baris",
                                         "pii_access": "Akses PII", "approved_by": "Disetujui"}),
                     hide_index=True, use_container_width=True)
    with lib.guarded("hak nyata di database (gov.v_effective_grants)"):
        g = lib.query("SELECT role_name, schema_name, object_name, object_type, privileges, row_level_security "
                      "FROM gov.v_effective_grants ORDER BY role_name, schema_name, object_name")
        st.markdown("**Hak nyata di database** (Technology) — untuk dibandingkan auditor dengan kebijakan tertulis.")
        r = st.selectbox("Role", sorted(g.role_name.unique()), key="grant_role")
        st.dataframe(g[g.role_name == r].drop(columns="role_name").rename(columns={
            "schema_name": "Skema", "object_name": "Objek", "object_type": "Jenis", "privileges": "Hak",
            "row_level_security": "RLS aktif"}), hide_index=True, use_container_width=True)

# ------------------------------------------------------------------ 4. privasi
with tabs[3]:
    st.markdown("PII pelanggan disimpan terpisah di skema `secure` dan hanya dirujuk lewat **hash** (pseudonim) di "
                "data warehouse. Persona yang boleh melihat pelanggan hanya mendapat versi **termasking**.")
    with lib.guarded("data pelanggan termasking (dw.v_customer_masked)"):
        cm = lib.query("SELECT customer_hash, full_name_masked, phone_masked, email_masked, age_band, gender, "
                       "member_since, home_outlet, source_count, is_erased FROM dw.v_customer_masked "
                       "WHERE full_name_masked IS NOT NULL ORDER BY customer_key LIMIT 50")
        cm[["email_masked", "age_band", "gender"]] = cm[["email_masked", "age_band", "gender"]].fillna("")
        cm["hash"] = cm.customer_hash.str[:12] + "…"
        st.dataframe(cm.drop(columns="customer_hash").rename(columns={
            "hash": "Hash pelanggan", "full_name_masked": "Nama", "phone_masked": "No HP", "email_masked": "Email",
            "age_band": "Usia", "gender": "Gender", "member_since": "Member sejak", "home_outlet": "Gerai asal",
            "source_count": "Jumlah sumber", "is_erased": "Sudah dihapus"}), hide_index=True,
            use_container_width=True, height=280)
        st.caption("`source_count` > 1 berarti satu pelanggan ditemukan di lebih dari satu sistem (POS member + nomor HP "
                   "di ekspor Excel) dan sudah digabung menjadi satu *golden record* (aturan U04).")

        st.markdown("**Akses PII asli dengan alasan tercatat** — hanya Data Steward, lewat `gov.read_customer_pii`.")
        with st.form("pii"):
            h = st.selectbox("Pelanggan", cm.customer_hash, format_func=lambda x: dict(
                zip(cm.customer_hash, cm.full_name_masked + " · " + cm.phone_masked)).get(x, x))
            reason = st.text_input("Alasan akses (min. 10 karakter)", placeholder="mis. verifikasi keluhan tiket CS-1042")
            go_ = st.form_submit_button("Buka data asli")
        if go_:
            try:
                pii = lib.query("SELECT full_name, phone_e164, email, birth_date FROM gov.read_customer_pii(%s, %s)",
                                (h, reason), cache=False)
                st.success("Akses diberikan dan **dicatat di gov.audit_log** (operasi READ_PII, beserta alasannya).")
                st.dataframe(pii, hide_index=True, use_container_width=True)
            except lib.AccessDenied as e:
                st.error(f"🔒 Ditolak oleh PostgreSQL: `{e}`")

# ------------------------------------------------------------------ 5. retensi
with tabs[4], lib.guarded("kebijakan retensi (gov.retention_policy)"):
    rp = lib.query("SELECT policy_id, data_object, period_label, date_basis, action, executor, legal_basis, is_active "
                   "FROM gov.retention_policy ORDER BY 1")
    st.dataframe(rp.rename(columns={"policy_id": "Kode", "data_object": "Data", "period_label": "Masa simpan",
                                    "date_basis": "Acuan umur", "action": "Tindakan", "executor": "Pelaksana",
                                    "legal_basis": "Dasar", "is_active": "Aktif"}),
                 hide_index=True, use_container_width=True)
    st.markdown("**Simulasi (dry-run)** — menghitung berapa baris yang *akan* terkena bila hari ini tanggal tertentu. "
                "Tidak ada data yang diubah; eksekusi sungguhan hanya boleh pada tanggal hari ini.")
    c1, c2 = st.columns([1, 3])
    as_of = c1.date_input("Seandainya hari ini", dt.date(2029, 12, 1), format="DD/MM/YYYY")
    if c1.button("Jalankan dry-run"):
        try:
            res = lib.query("SELECT * FROM gov.apply_retention(true, %s)", (as_of,), cache=False)
            c2.dataframe(res.rename(columns={"policy_id": "Kode", "data_object": "Data", "action": "Tindakan",
                                             "cutoff": "Batas tanggal", "affected_rows": "Baris terkena",
                                             "note": "Catatan"}), hide_index=True, use_container_width=True,
                            column_config={"Baris terkena": st.column_config.NumberColumn(format="%d")})
            c2.caption("Hasil dry-run juga dicatat di `gov.retention_log` beserta persona yang menjalankannya.")
        except lib.AccessDenied as e:
            c2.error(f"🔒 Hanya Data Steward yang boleh menjalankan retensi. Ditolak oleh PostgreSQL: `{e}`")
    with lib.guarded("log retensi (gov.retention_log)"):
        lg = lib.query("SELECT run_at, as_of, dry_run, policy_id, cutoff, affected_rows, executed_by "
                       "FROM gov.retention_log ORDER BY run_at DESC LIMIT 28", cache=False)
        if not lg.empty:
            lg["run_at"] = pd.to_datetime(lg.run_at).dt.tz_convert(lib.TZ).dt.strftime("%d-%m-%Y %H:%M:%S")
            st.markdown("**Log retensi terakhir**")
            st.dataframe(lg.rename(columns={"run_at": "Waktu (WIB)", "as_of": "Seandainya tanggal", "dry_run": "Dry-run",
                                            "policy_id": "Kode", "cutoff": "Batas", "affected_rows": "Baris",
                                            "executed_by": "Dijalankan oleh"}), hide_index=True, use_container_width=True)

# ------------------------------------------------------------------ 6. audit
with tabs[5], lib.guarded("jejak audit (gov.audit_log)"):
    au = lib.query("SELECT audit_id, changed_at, db_user, login_user, application, table_name, operation, row_key, "
                   "changes FROM gov.audit_log ORDER BY audit_id DESC LIMIT 500", cache=False)
    st.markdown("Setiap perubahan pada data master, kebijakan, dan PII dicatat oleh *trigger* database — termasuk "
                "**siapa** (persona aktif dan akun login), **kapan**, dan **apa yang berubah** (nilai PII tidak "
                "pernah ditulis ke log). Tidak ada role yang boleh mengubah atau menghapus log ini (append-only).")
    if au.empty:
        st.info("Belum ada catatan audit.")
    else:
        s = au.groupby(["operation", "table_name"]).size().reset_index(name="jumlah")
        c1, c2 = st.columns([1, 2])
        c1.dataframe(s.rename(columns={"operation": "Operasi", "table_name": "Tabel", "jumlah": "Jumlah"}),
                     hide_index=True, use_container_width=True)
        ops = c2.multiselect("Filter operasi", sorted(au.operation.unique()))
        v = au[au.operation.isin(ops)] if ops else au
        v = v.assign(changed_at=pd.to_datetime(v.changed_at).dt.tz_convert(lib.TZ).dt.strftime("%d-%m-%Y %H:%M:%S"),
                     row_key=v.row_key.astype(str), changes=v.changes.astype(str))
        c2.dataframe(v.rename(columns={"audit_id": "ID", "changed_at": "Waktu (WIB)", "db_user": "Persona",
                                       "login_user": "Login", "application": "Aplikasi", "table_name": "Tabel",
                                       "operation": "Operasi", "row_key": "Kunci baris", "changes": "Perubahan"}),
                     hide_index=True, use_container_width=True, height=380)
