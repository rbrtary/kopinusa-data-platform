-- Screenshot 14 | Hak penghapusan data pribadi (UU No. 27/2022 PDP)
-- Dijalankan di dalam BEGIN ... ROLLBACK: hanya demonstrasi, data asli TIDAK berubah.
-- Jalankan: docker compose exec -T dw-db psql -U postgres -d kopinusa_dw < scripts/demo/14_hak_dihapus_uu_pdp.sql
\pset pager off
\pset footer off
BEGIN;
SELECT phone_e164 AS nomor FROM secure.customer_pii WHERE phone_e164 IS NOT NULL ORDER BY customer_hash LIMIT 1 \gset
\echo '=== 1. Sebelum: data pelanggan (dilihat Data Steward, termasking) ==='
SELECT left(d.customer_hash, 12) || '...' AS customer_hash, m.full_name_masked, m.phone_masked, d.gender, d.age_band,
       (SELECT count(*) FROM dw.fact_transaction f WHERE f.customer_key = d.customer_key) AS transaksi
  FROM dw.dim_customer d JOIN dw.v_customer_masked m USING (customer_key)
 WHERE m.customer_hash = (SELECT customer_hash FROM secure.customer_pii WHERE phone_e164 = :'nomor');
\echo '=== 2. Pelanggan meminta datanya dihapus -> Data Steward menjalankan gov.forget_customer ==='
SET ROLE kn_data_steward;
SELECT left(customer_hash, 12) || '...' AS customer_hash, transactions_kept, status FROM gov.forget_customer(:'nomor');
RESET ROLE;
\echo '=== 3. Pipeline mencoba memuat ulang PII dari sistem sumber -> trigger menolak mengisinya lagi ==='
UPDATE secure.customer_pii SET full_name = 'Nama Dari Sumber', phone_e164 = :'nomor'
 WHERE customer_hash = (SELECT customer_hash FROM gov.erasure_register ORDER BY requested_at DESC LIMIT 1);
\echo '=== 4. Sesudah: identitas hilang, angka penjualan tetap utuh ==='
SELECT left(d.customer_hash, 12) || '...' AS customer_hash, p.full_name, p.phone_e164, d.gender, d.age_band, d.is_erased,
       (SELECT count(*) FROM dw.fact_transaction f WHERE f.customer_key = d.customer_key) AS transaksi
  FROM dw.dim_customer d JOIN secure.customer_pii p USING (customer_hash)
 WHERE d.customer_hash = (SELECT customer_hash FROM gov.erasure_register ORDER BY requested_at DESC LIMIT 1);
SELECT audit_id, db_user AS persona, operation, changes FROM gov.audit_log ORDER BY audit_id DESC LIMIT 3;
ROLLBACK;
\echo '=== (ROLLBACK: demo selesai, data dikembalikan) ==='
