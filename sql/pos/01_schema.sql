-- ============================================================================
-- S1 - Database POS modern (OLTP) KopiNusa  |  database: kopinusa_pos
-- Dipakai 4 outlet (SMG01, SMG02, SMG03, SLO01). Ini SISTEM SUMBER, bukan
-- warehouse: desainnya ternormalisasi untuk mencatat transaksi, dan sengaja
-- tidak terlalu ketat (seperti POS nyata) sehingga data kotor bisa masuk.
-- ============================================================================
CREATE SCHEMA IF NOT EXISTS pos;
SET search_path TO pos;

CREATE TABLE outlet (
    outlet_code  VARCHAR(10) PRIMARY KEY,
    outlet_name  TEXT NOT NULL,
    city         TEXT NOT NULL,
    area_type    TEXT,
    pos_system   TEXT,
    open_hour    SMALLINT,
    close_hour   SMALLINT
);

CREATE TABLE product (
    product_code VARCHAR(10) PRIMARY KEY,
    product_name TEXT NOT NULL,
    category     TEXT NOT NULL,
    temperature  TEXT,
    price        INTEGER NOT NULL,          -- harga berlaku saat ini
    updated_at   TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE product_price_history (
    product_code VARCHAR(10) REFERENCES product(product_code),
    price        INTEGER NOT NULL,
    valid_from   DATE NOT NULL,
    valid_to     DATE,
    PRIMARY KEY (product_code, valid_from)
);

CREATE TABLE member (
    member_id    VARCHAR(10) PRIMARY KEY,
    full_name    TEXT,
    phone        TEXT,                      -- format bebas (tidak divalidasi POS)
    email        TEXT,
    birth_date   DATE,
    gender       CHAR(1),
    home_outlet  VARCHAR(10) REFERENCES outlet(outlet_code),
    join_date    DATE
);

CREATE TABLE sales_transaction (
    trx_id          VARCHAR(40) PRIMARY KEY,
    outlet_code     VARCHAR(10) NOT NULL REFERENCES outlet(outlet_code),
    cashier_id      VARCHAR(20),
    member_id       VARCHAR(10),           -- tanpa FK: POS menerima ID member offline
    channel         VARCHAR(10),           -- DINE_IN / TAKEAWAY
    payment_method  VARCHAR(20),           -- bisa kosong (bug aplikasi kasir)
    created_at      TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    served_at       TIMESTAMPTZ,
    subtotal        INTEGER NOT NULL,
    discount_amount INTEGER NOT NULL DEFAULT 0,
    total_amount    INTEGER NOT NULL,
    status          VARCHAR(10) NOT NULL DEFAULT 'PAID',
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE sales_item (
    trx_id       VARCHAR(40) REFERENCES sales_transaction(trx_id),
    line_no      SMALLINT,
    product_code VARCHAR(10) REFERENCES product(product_code),
    qty          INTEGER NOT NULL,          -- tanpa CHECK: qty negatif bisa lolos (typo kasir)
    unit_price   INTEGER NOT NULL,
    line_total   INTEGER NOT NULL,
    PRIMARY KEY (trx_id, line_no)
);

-- Indeks untuk ekstraksi inkremental (watermark updated_at) oleh pipeline ETL
CREATE INDEX idx_trx_updated_at ON sales_transaction (updated_at);
CREATE INDEX idx_trx_outlet_time ON sales_transaction (outlet_code, created_at);
