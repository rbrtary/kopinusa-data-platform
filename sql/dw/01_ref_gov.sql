-- ============================================================================
-- Master data (ref) & tata kelola (gov). Idempoten: aman dijalankan berulang.
-- ============================================================================

-- ---------------------------------------------------------------- ref (MDM)
CREATE TABLE IF NOT EXISTS ref.outlet_master (
    outlet_code  VARCHAR(10) PRIMARY KEY,
    outlet_name  TEXT NOT NULL,
    city         TEXT NOT NULL,
    area_type    TEXT NOT NULL,
    pos_system   TEXT NOT NULL,
    open_hour    SMALLINT NOT NULL,
    close_hour   SMALLINT NOT NULL
);
CREATE TABLE IF NOT EXISTS ref.product_master (
    product_code VARCHAR(10) PRIMARY KEY,
    product_name TEXT NOT NULL,
    category     TEXT NOT NULL,
    temperature  TEXT NOT NULL,
    is_signature BOOLEAN NOT NULL DEFAULT false
);
CREATE TABLE IF NOT EXISTS ref.product_price (
    product_code VARCHAR(10) REFERENCES ref.product_master,
    price        INTEGER NOT NULL,
    valid_from   DATE NOT NULL,
    valid_to     DATE,
    PRIMARY KEY (product_code, valid_from)
);
-- Crosswalk nama menu dari sistem lain -> SKU baku (golden record produk)
CREATE TABLE IF NOT EXISTS ref.product_alias (
    alias_norm   TEXT PRIMARY KEY,           -- nama yang sudah dinormalisasi
    product_code VARCHAR(10) NOT NULL REFERENCES ref.product_master,
    source       TEXT NOT NULL,              -- steward / fuzzy
    match_method TEXT NOT NULL,              -- curated / exact / fuzzy
    confidence   NUMERIC(5,1) NOT NULL,
    approved_by  TEXT,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS ref.outlet_alias (
    alias_norm   TEXT PRIMARY KEY,
    outlet_code  VARCHAR(10) NOT NULL REFERENCES ref.outlet_master,
    match_method TEXT NOT NULL,
    confidence   NUMERIC(5,1) NOT NULL
);
CREATE TABLE IF NOT EXISTS ref.holiday (
    tanggal DATE PRIMARY KEY,
    nama    TEXT NOT NULL,
    jenis   TEXT NOT NULL                    -- libur_nasional / cuti_bersama
);

-- ---------------------------------------------------------------- gov
CREATE TABLE IF NOT EXISTS gov.etl_run (
    run_id      SERIAL PRIMARY KEY,
    pipeline    TEXT NOT NULL,
    started_at  TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    finished_at TIMESTAMPTZ,
    status      TEXT NOT NULL DEFAULT 'RUNNING',
    note        TEXT
);
-- Lineage: setiap langkah mencatat sumber -> target dan jumlah baris
CREATE TABLE IF NOT EXISTS gov.etl_step_log (
    run_id        INTEGER REFERENCES gov.etl_run,
    step          TEXT NOT NULL,
    source        TEXT,
    target        TEXT,
    rows_in       BIGINT,
    rows_out      BIGINT,
    rows_rejected BIGINT,
    started_at    TIMESTAMPTZ,
    finished_at   TIMESTAMPTZ,
    note          TEXT
);
CREATE TABLE IF NOT EXISTS gov.dq_rule (
    rule_id     VARCHAR(5) PRIMARY KEY,
    dimension   TEXT NOT NULL,
    source      TEXT NOT NULL,
    description TEXT NOT NULL,
    threshold   NUMERIC(5,2) NOT NULL,
    critical    BOOLEAN NOT NULL DEFAULT false,
    action      TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS gov.dq_result (
    run_id      INTEGER REFERENCES gov.etl_run,
    rule_id     VARCHAR(5) REFERENCES gov.dq_rule,
    source      VARCHAR(5) NOT NULL,        -- S1..S5 / RT
    stage       TEXT NOT NULL,              -- raw (sebelum) / clean (sesudah)
    checked     BIGINT NOT NULL,
    passed      BIGINT NOT NULL,
    score       NUMERIC(6,2) NOT NULL,
    passed_threshold BOOLEAN NOT NULL,
    measured_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (run_id, rule_id, source, stage)
);
CREATE TABLE IF NOT EXISTS gov.quarantine_log (
    run_id     INTEGER REFERENCES gov.etl_run,
    source     TEXT NOT NULL,
    record_key TEXT,
    rule_id    VARCHAR(5),
    reason     TEXT NOT NULL,
    payload    JSONB,
    logged_at  TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE IF NOT EXISTS gov.mdm_review_queue (
    entity       TEXT NOT NULL,             -- product / outlet
    alias_norm   TEXT NOT NULL,
    source       TEXT NOT NULL,
    best_match   TEXT,
    score        NUMERIC(5,1),
    status       TEXT NOT NULL DEFAULT 'PENDING',
    PRIMARY KEY (entity, alias_norm)
);

-- Ekstraksi inkremental: watermark per sumber & daftar file yang sudah diproses
CREATE TABLE IF NOT EXISTS gov.etl_watermark (
    source     TEXT PRIMARY KEY,
    last_value TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE IF NOT EXISTS gov.etl_file_log (
    file_path     TEXT PRIMARY KEY,
    sha256        CHAR(64) NOT NULL,
    rows_read     BIGINT,
    processed_run INTEGER REFERENCES gov.etl_run,
    processed_at  TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
