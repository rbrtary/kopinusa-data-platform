-- ============================================================================
-- Star schema KopiNusa - FACT CONSTELLATION (3 fakta berbagi dimensi)
-- Lihat BLUEPRINT §9.3. Idempoten.
-- ============================================================================

-- ------------------------------------------------------------- DIMENSI
CREATE TABLE IF NOT EXISTS dw.dim_date (
    date_key       INTEGER PRIMARY KEY,          -- YYYYMMDD
    full_date      DATE NOT NULL UNIQUE,
    day_of_week    SMALLINT NOT NULL,            -- 1=Senin .. 7=Minggu
    day_name       TEXT NOT NULL,
    is_weekend     BOOLEAN NOT NULL,
    week_of_year   SMALLINT NOT NULL,
    month          SMALLINT NOT NULL,
    month_name     TEXT NOT NULL,
    quarter        SMALLINT NOT NULL,
    year           SMALLINT NOT NULL,
    is_holiday     BOOLEAN NOT NULL,             -- libur nasional ATAU cuti bersama
    holiday_name   TEXT,
    is_payday_window BOOLEAN NOT NULL            -- tgl 25-akhir bulan & 1-3
);

CREATE TABLE IF NOT EXISTS dw.dim_time (
    hour_key  SMALLINT PRIMARY KEY,              -- 0..23
    hour_label TEXT NOT NULL,                    -- "17:00"
    daypart   TEXT NOT NULL                      -- Pagi/Siang/Sore/Malam
);

CREATE TABLE IF NOT EXISTS dw.dim_outlet (
    outlet_key  SERIAL PRIMARY KEY,
    outlet_code VARCHAR(10) NOT NULL UNIQUE,
    outlet_name TEXT NOT NULL,
    city        TEXT NOT NULL,
    area_type   TEXT NOT NULL,
    pos_system  TEXT NOT NULL,
    open_hour   SMALLINT NOT NULL,
    close_hour  SMALLINT NOT NULL
);

-- SCD Type 2: satu SKU bisa punya beberapa versi (perubahan harga 1 Agustus)
CREATE TABLE IF NOT EXISTS dw.dim_product (
    product_key  SERIAL PRIMARY KEY,
    product_code VARCHAR(10) NOT NULL,
    product_name TEXT NOT NULL,
    category     TEXT NOT NULL,
    temperature  TEXT NOT NULL,
    is_signature BOOLEAN NOT NULL,
    price        INTEGER NOT NULL,
    valid_from   DATE NOT NULL,
    valid_to     DATE NOT NULL DEFAULT '9999-12-31',
    is_current   BOOLEAN NOT NULL,
    UNIQUE (product_code, valid_from)
);

CREATE TABLE IF NOT EXISTS dw.dim_channel (
    channel_key     SMALLINT PRIMARY KEY,
    channel_code    VARCHAR(12) NOT NULL UNIQUE,
    channel_name    TEXT NOT NULL,
    channel_group   TEXT NOT NULL,           -- Offline / Delivery
    commission_rate NUMERIC(4,2) NOT NULL
);

CREATE TABLE IF NOT EXISTS dw.dim_payment (
    payment_key SMALLINT PRIMARY KEY,
    method      TEXT NOT NULL UNIQUE
);

-- Tanpa PII: hanya hash nomor HP (pseudonim). PII asli di secure.customer_pii
CREATE TABLE IF NOT EXISTS dw.dim_customer (
    customer_key  SERIAL PRIMARY KEY,
    customer_hash CHAR(64) NOT NULL UNIQUE,
    member_since  DATE,
    home_outlet   VARCHAR(10),
    gender        CHAR(1),
    age_band      TEXT,
    source_count  SMALLINT NOT NULL          -- berapa catatan sumber yang digabung (MDM)
);

CREATE TABLE IF NOT EXISTS dw.dim_weather_hour (
    weather_hour_key SERIAL PRIMARY KEY,
    city          TEXT NOT NULL,
    full_date     DATE NOT NULL,
    hour          SMALLINT NOT NULL,
    temperature_c NUMERIC(4,1) NOT NULL,
    humidity_pct  SMALLINT,
    precip_mm     NUMERIC(5,1) NOT NULL,
    is_raining    BOOLEAN NOT NULL,           -- >= 0.5 mm/jam
    weather_desc  TEXT NOT NULL,
    UNIQUE (city, full_date, hour)
);

CREATE TABLE IF NOT EXISTS dw.dim_review_platform (
    platform_key  SMALLINT PRIMARY KEY,
    platform_name TEXT NOT NULL UNIQUE
);

-- ------------------------------------------------------------- FAKTA
-- Grain: 1 transaksi / pesanan (semua kanal)
CREATE TABLE IF NOT EXISTS dw.fact_transaction (
    source_system    VARCHAR(10) NOT NULL,    -- POS / EXCEL / GOFOOD / GRABFOOD
    source_trx_id    VARCHAR(40) NOT NULL,
    date_key         INTEGER NOT NULL REFERENCES dw.dim_date,
    hour_key         SMALLINT NOT NULL REFERENCES dw.dim_time,
    outlet_key       INTEGER NOT NULL REFERENCES dw.dim_outlet,
    channel_key      SMALLINT NOT NULL REFERENCES dw.dim_channel,
    payment_key      SMALLINT NOT NULL REFERENCES dw.dim_payment,
    customer_key     INTEGER REFERENCES dw.dim_customer,
    weather_hour_key INTEGER REFERENCES dw.dim_weather_hour,
    trx_ts           TIMESTAMPTZ NOT NULL,
    items_count      SMALLINT NOT NULL,
    gross_amount     INTEGER NOT NULL,
    discount_amount  INTEGER NOT NULL,
    commission_amount INTEGER NOT NULL,
    net_amount       INTEGER NOT NULL,
    wait_minutes     NUMERIC(5,1),            -- hanya POS modern
    is_cancelled     BOOLEAN NOT NULL,
    load_path        VARCHAR(10) NOT NULL,    -- batch / realtime
    batch_id         INTEGER,
    loaded_at        TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (source_system, source_trx_id)
);

-- Grain: 1 item dalam 1 transaksi / pesanan
CREATE TABLE IF NOT EXISTS dw.fact_sales_line (
    source_system   VARCHAR(10) NOT NULL,
    source_trx_id   VARCHAR(40) NOT NULL,
    line_no         SMALLINT NOT NULL,
    date_key        INTEGER NOT NULL REFERENCES dw.dim_date,
    hour_key        SMALLINT NOT NULL REFERENCES dw.dim_time,
    outlet_key      INTEGER NOT NULL REFERENCES dw.dim_outlet,
    product_key     INTEGER NOT NULL REFERENCES dw.dim_product,
    channel_key     SMALLINT NOT NULL REFERENCES dw.dim_channel,
    customer_key    INTEGER REFERENCES dw.dim_customer,
    qty             SMALLINT NOT NULL,
    unit_price      INTEGER NOT NULL,
    gross_amount    INTEGER NOT NULL,
    is_cancelled    BOOLEAN NOT NULL,
    load_path       VARCHAR(10) NOT NULL,
    batch_id        INTEGER,
    PRIMARY KEY (source_system, source_trx_id, line_no)
);

-- Grain: 1 ulasan
CREATE TABLE IF NOT EXISTS dw.fact_review (
    review_id       VARCHAR(20) PRIMARY KEY,
    date_key        INTEGER NOT NULL REFERENCES dw.dim_date,
    hour_key        SMALLINT NOT NULL REFERENCES dw.dim_time,
    outlet_key      INTEGER NOT NULL REFERENCES dw.dim_outlet,
    platform_key    SMALLINT NOT NULL REFERENCES dw.dim_review_platform,
    rating          SMALLINT NOT NULL,
    has_text        BOOLEAN NOT NULL,
    word_count      SMALLINT NOT NULL,
    sentiment_score NUMERIC(4,2),             -- -1 .. 1
    sentiment_label TEXT,                     -- positif / netral / negatif
    -- aspek: -1 dikeluhkan, 0 tidak disebut, 1 dipuji
    asp_rasa        SMALLINT NOT NULL,
    asp_harga       SMALLINT NOT NULL,
    asp_pelayanan   SMALLINT NOT NULL,
    asp_kecepatan   SMALLINT NOT NULL,
    asp_suasana     SMALLINT NOT NULL,
    asp_kebersihan  SMALLINT NOT NULL,
    batch_id        INTEGER
);
CREATE TABLE IF NOT EXISTS dw.review_text (
    review_id  VARCHAR(20) PRIMARY KEY REFERENCES dw.fact_review,
    text_raw   TEXT,
    text_clean TEXT
);

CREATE INDEX IF NOT EXISTS ix_ft_date_outlet ON dw.fact_transaction (date_key, outlet_key);
CREATE INDEX IF NOT EXISTS ix_fsl_date_outlet ON dw.fact_sales_line (date_key, outlet_key);
CREATE INDEX IF NOT EXISTS ix_fsl_product ON dw.fact_sales_line (product_key);
CREATE INDEX IF NOT EXISTS ix_fr_outlet_date ON dw.fact_review (outlet_key, date_key);

-- ------------------------------------------------------------- PII (terpisah)
CREATE TABLE IF NOT EXISTS secure.customer_pii (
    customer_hash CHAR(64) PRIMARY KEY,
    full_name     TEXT,
    phone_e164    TEXT,
    email         TEXT,
    birth_date    DATE,
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
