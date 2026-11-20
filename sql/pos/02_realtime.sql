-- ============================================================================
-- S1 - Jalur REALTIME: event outbox + trigger + NOTIFY
-- Pengembangan dari materi "Realtime Data Processing" (transaction_events +
-- pg_notify). Bedanya: tabel outbox punya kolom processed_at, sehingga event
-- yang terlewat saat listener mati tetap bisa diproses ulang (tidak hilang).
-- ============================================================================
SET search_path TO pos;

CREATE TABLE event_outbox (
    event_id     BIGSERIAL PRIMARY KEY,
    trx_id       VARCHAR(40) NOT NULL,
    outlet_code  VARCHAR(10) NOT NULL,
    event_type   VARCHAR(30) NOT NULL DEFAULT 'SALE_CREATED',
    payload      JSONB NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    processed_at TIMESTAMPTZ                -- diisi oleh rt-processor
);
CREATE INDEX idx_outbox_unprocessed ON event_outbox (event_id) WHERE processed_at IS NULL;

CREATE OR REPLACE FUNCTION fn_publish_sale_event() RETURNS trigger
LANGUAGE plpgsql
SET search_path = pos     -- trigger dipanggil dari koneksi mana pun
AS $$
DECLARE
    v_event_id BIGINT;
    v_payload  JSONB;
BEGIN
    v_payload := jsonb_build_object(
        'trx_id',       NEW.trx_id,
        'outlet_code',  NEW.outlet_code,
        'total_amount', NEW.total_amount,
        'created_at',   NEW.created_at
    );
    -- 1) catat di outbox (tahan banting, ikut transaksi yang sama)
    INSERT INTO pos.event_outbox (trx_id, outlet_code, payload)
    VALUES (NEW.trx_id, NEW.outlet_code, v_payload)
    RETURNING event_id INTO v_event_id;
    -- 2) kabari listener; notifikasi baru terkirim saat COMMIT
    PERFORM pg_notify('kopinusa_sales', (v_payload || jsonb_build_object('event_id', v_event_id))::text);
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_publish_sale_event
AFTER INSERT ON sales_transaction
FOR EACH ROW EXECUTE FUNCTION fn_publish_sale_event();

-- Catatan: data historis (Mei-Okt) dimuat dengan
--   SET session_replication_role = replica;
-- sehingga trigger tidak menyala untuk 160 ribu baris lama. Hanya transaksi
-- baru dari pos-simulator yang menjadi event realtime.
