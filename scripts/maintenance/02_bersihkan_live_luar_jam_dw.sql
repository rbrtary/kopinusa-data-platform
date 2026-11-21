-- Pembersihan SEKALI JALAN (dw-db): pasangan dari 01_..._pos.sql dengan kriteria yang sama
-- (jam transaksi WIB di luar jam buka outlet), agar POS, outbox, rt.event_log, dan DW tetap konsisten.
-- Jalankan: docker compose exec -T dw-db psql -U postgres -d kopinusa_dw < scripts/maintenance/02_bersihkan_live_luar_jam_dw.sql
\set ON_ERROR_STOP 1
\pset footer off
BEGIN;
CREATE TEMP TABLE bad AS
SELECT e.trx_id
  FROM rt.event_log e
  JOIN dw.dim_outlet o USING (outlet_code)
 WHERE NOT (extract(hour FROM e.committed_at AT TIME ZONE 'Asia/Jakarta') >= o.open_hour
        AND extract(hour FROM e.committed_at AT TIME ZONE 'Asia/Jakarta') <  o.close_hour);
SELECT count(*) AS event_live_di_luar_jam_buka FROM bad;
DELETE FROM dw.fact_sales_line  WHERE source_system = 'POS' AND source_trx_id IN (SELECT trx_id FROM bad);
DELETE FROM dw.fact_transaction WHERE source_system = 'POS' AND source_trx_id IN (SELECT trx_id FROM bad);
DELETE FROM rt.alert             WHERE split_part(message, ':', 1) IN (SELECT trx_id FROM bad);
DELETE FROM gov.quarantine_log   WHERE source IN ('RT', 'S1') AND record_key IN (SELECT trx_id FROM bad);
DELETE FROM rt.event_log         WHERE trx_id IN (SELECT trx_id FROM bad);
SELECT (SELECT count(*) FROM rt.event_log) AS sisa_event_log,
       (SELECT count(*) FROM dw.fact_transaction WHERE source_trx_id LIKE 'TRX-%-L%') AS sisa_transaksi_live_di_dw;
COMMIT;
