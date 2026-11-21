-- Screenshot 13 | Privasi: PII termasking, PII asli hanya lewat fungsi + alasan + tercatat
-- Jalankan: docker compose exec -T dw-db psql -U kn_dashboard -d kopinusa_dw < scripts/demo/13_privasi_pii.sql
\pset pager off
\pset footer off
\set QUIET on
CREATE FUNCTION pg_temp.uji(p_persona TEXT, p_sql TEXT) RETURNS TEXT LANGUAGE plpgsql AS $$
DECLARE v TEXT;
BEGIN
    IF p_persona IS NOT NULL THEN EXECUTE format('SET ROLE %I', p_persona); END IF;
    EXECUTE p_sql INTO v;
    RESET ROLE;
    RETURN 'BOLEH   -> ' || coalesce(v, 'ok');
EXCEPTION WHEN others THEN
    RETURN 'DITOLAK -> ' || SQLERRM;
END $$;
\set QUIET off
\echo '=== 1. kn_marketing melihat pelanggan -> nama, HP, email TERMASKING ==='
SET ROLE kn_marketing;
SELECT left(customer_hash, 12) || '...' AS customer_hash, full_name_masked, phone_masked, email_masked, age_band, home_outlet
  FROM dw.v_customer_masked WHERE full_name_masked IS NOT NULL AND email_masked IS NOT NULL
 ORDER BY customer_key LIMIT 5;
RESET ROLE;
\echo '=== 2. Percobaan membuka PII asli ==='
SELECT persona, percobaan, pg_temp.uji(persona, sql) AS hasil
  FROM (VALUES
    (1, 'kn_marketing',    'buka tabel secure.customer_pii langsung',
        'SELECT full_name FROM secure.customer_pii LIMIT 1'),
    (2, 'kn_data_steward', 'gov.read_customer_pii dengan alasan "cek"',
        'SELECT full_name FROM gov.read_customer_pii((SELECT customer_hash FROM dw.dim_customer ORDER BY customer_key LIMIT 1), ''cek'')')
  ) AS t(no, persona, percobaan, sql) ORDER BY no;
\echo '=== 3. kn_data_steward dengan alasan yang jelas -> boleh, dan TERCATAT di audit log ==='
SET ROLE kn_data_steward;
SELECT left(customer_hash, 12) || '...' AS customer_hash, full_name, phone_e164
  FROM gov.read_customer_pii((SELECT customer_hash FROM dw.dim_customer ORDER BY customer_key LIMIT 1),
                             'Verifikasi duplikat pelanggan pada antrean MDM');
SELECT audit_id, changed_at::timestamp(0) AS waktu, db_user AS persona, login_user, operation, changes ->> 'reason' AS alasan
  FROM gov.audit_log WHERE operation = 'READ_PII' ORDER BY audit_id DESC LIMIT 1;
RESET ROLE;
