-- ============================================================================
-- Speed layer (realtime): log event, alert, dan KPI hari ini. Idempoten.
-- ============================================================================
CREATE TABLE IF NOT EXISTS rt.event_log (
    event_id     BIGINT PRIMARY KEY,              -- = pos.event_outbox.event_id
    trx_id       VARCHAR(40) NOT NULL,
    outlet_code  VARCHAR(10) NOT NULL,
    committed_at TIMESTAMPTZ NOT NULL,            -- waktu transaksi tersimpan di POS
    received_at  TIMESTAMPTZ NOT NULL,            -- waktu diterima rt-processor
    loaded_at    TIMESTAMPTZ NOT NULL,            -- waktu selesai masuk DW
    latency_ms   NUMERIC(10,2) NOT NULL,          -- received - committed (latensi notifikasi)
    e2e_ms       NUMERIC(10,2) NOT NULL,          -- loaded - committed  (ujung ke ujung)
    via          TEXT NOT NULL,                   -- notify / catch-up (dari outbox)
    status       TEXT NOT NULL,                   -- LOADED / REJECTED
    error        TEXT
);
CREATE INDEX IF NOT EXISTS ix_rt_event_received ON rt.event_log (received_at);

CREATE TABLE IF NOT EXISTS rt.alert (
    alert_id    BIGSERIAL PRIMARY KEY,
    raised_at   TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    outlet_code VARCHAR(10),
    alert_type  TEXT NOT NULL,                    -- TRANSAKSI_TIDAK_VALID / OUTLET_SEPI / LATENSI_TINGGI
    severity    TEXT NOT NULL,                    -- INFO / WARNING / CRITICAL
    message     TEXT NOT NULL
);

-- KPI hari ini per outlet: VIEW di atas fakta (selalu konsisten, tanpa tabel tambahan)
CREATE OR REPLACE VIEW rt.v_kpi_today AS
SELECT o.outlet_code, o.outlet_name, o.city,
       count(*) FILTER (WHERE NOT f.is_cancelled)                       AS trx_count,
       coalesce(sum(f.gross_amount) FILTER (WHERE NOT f.is_cancelled),0) AS revenue,
       round(avg(f.wait_minutes), 1)                                    AS avg_wait_min,
       max(f.trx_ts)                                                    AS last_trx_at
FROM dw.dim_outlet o
LEFT JOIN dw.fact_transaction f
       ON f.outlet_key = o.outlet_key
      AND f.date_key = to_char(now() AT TIME ZONE 'Asia/Jakarta', 'YYYYMMDD')::int
GROUP BY o.outlet_code, o.outlet_name, o.city;

-- Koreksi batch layer atas speed layer (prinsip Lambda): transaksi yang sempat dimuat
-- realtime tetapi tidak lolos batch (ditolak aturan kritis / terdeteksi dobel) dihapus
-- dari fakta dan dicatat di sini, agar laporan integritas tetap bisa direkonsiliasi.
CREATE TABLE IF NOT EXISTS rt.batch_correction (
    trx_id       VARCHAR(40) PRIMARY KEY,
    run_id       BIGINT NOT NULL,
    rule_id      TEXT NOT NULL,                   -- V01 / V03 / U01
    reason       TEXT NOT NULL,
    corrected_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
