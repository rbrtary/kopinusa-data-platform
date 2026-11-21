-- Pembersihan SEKALI JALAN (pos-db): transaksi live dari simulator kasir yang dibuat saat
-- outlet tutup. Penyebab: versi awal simulator tidak memeriksa jam buka (bug, sudah diperbaiki).
-- Hanya menyentuh transaksi live (ID berakhiran -Lnnnnn); data historis tidak tersentuh.
-- Jalankan: docker compose exec -T pos-db psql -U postgres -d kopinusa_pos < scripts/maintenance/01_bersihkan_live_luar_jam_pos.sql
\set ON_ERROR_STOP 1
\pset footer off
BEGIN;
CREATE TEMP TABLE bad AS
SELECT t.trx_id
  FROM pos.sales_transaction t
  JOIN pos.outlet o USING (outlet_code)
 WHERE t.trx_id LIKE 'TRX-%-L%'
   AND NOT (extract(hour FROM t.created_at AT TIME ZONE 'Asia/Jakarta') >= o.open_hour
        AND extract(hour FROM t.created_at AT TIME ZONE 'Asia/Jakarta') <  o.close_hour);
SELECT count(*) AS transaksi_live_di_luar_jam_buka FROM bad;
DELETE FROM pos.event_outbox     WHERE trx_id IN (SELECT trx_id FROM bad);
DELETE FROM pos.sales_item       WHERE trx_id IN (SELECT trx_id FROM bad);
DELETE FROM pos.sales_transaction WHERE trx_id IN (SELECT trx_id FROM bad);
SELECT (SELECT count(*) FROM pos.sales_transaction WHERE trx_id LIKE 'TRX-%-L%') AS sisa_transaksi_live,
       (SELECT count(*) FROM pos.event_outbox) AS sisa_event_outbox;
COMMIT;
