-- Screenshot 12 | Least privilege: tiap persona hanya bisa membuka data sesuai tugasnya
-- Setiap percobaan dijalankan sebagai persona tersebut (SET ROLE). Penolakan dari database
-- ditangkap dan ditampilkan sebagai baris hasil, agar semuanya terbaca dalam satu tabel.
-- Jalankan: docker compose exec -T dw-db psql -U kn_dashboard -d kopinusa_dw < scripts/demo/12_hak_akses_persona.sql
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
    RETURN 'DITOLAK -> ' || SQLERRM;          -- perubahan SET ROLE ikut dibatalkan otomatis
END $$;
\set QUIET off
\echo '=== Uji hak akses per persona (akun login: kn_dashboard) ==='
SELECT coalesce(persona, 'kn_dashboard (tanpa persona)') AS persona, percobaan,
       pg_temp.uji(persona, sql) AS hasil
  FROM (VALUES
    (1,  NULL,             'baca mart.daily_outlet_kpi',            'SELECT count(*) || '' baris'' FROM mart.daily_outlet_kpi'),
    (2,  'kn_marketing',   'baca ulasan dw.fact_review',            'SELECT count(*) || '' ulasan'' FROM dw.fact_review'),
    (3,  'kn_marketing',   'baca pendapatan mart.revenue_by_channel','SELECT sum(net_revenue)::text FROM mart.revenue_by_channel'),
    (4,  'kn_finance',     'baca pendapatan mart.revenue_by_channel','SELECT ''Rp '' || sum(net_revenue) FROM mart.revenue_by_channel'),
    (5,  'kn_finance',     'baca pelanggan dw.v_customer_masked',   'SELECT count(*)::text FROM dw.v_customer_masked'),
    (6,  'kn_executive',   'baca pelanggan termasking',             'SELECT count(*) || '' pelanggan'' FROM dw.v_customer_masked'),
    (7,  'kn_executive',   'baca PII asli secure.customer_pii',     'SELECT count(*)::text FROM secure.customer_pii'),
    (8,  'kn_auditor',     'baca jejak gov.audit_log',              'SELECT count(*) || '' baris audit'' FROM gov.audit_log'),
    (9,  'kn_auditor',     'baca data bisnis dw.fact_transaction',  'SELECT count(*)::text FROM dw.fact_transaction'),
    (10, 'kn_auditor',     'HAPUS jejak gov.audit_log',             'WITH d AS (DELETE FROM gov.audit_log RETURNING 1) SELECT count(*)::text FROM d'),
    (11, 'kn_data_steward','UBAH data fakta dw.fact_transaction',   'WITH u AS (UPDATE dw.fact_transaction SET gross_amount = 0 RETURNING 1) SELECT count(*)::text FROM u'),
    (12, 'kn_marketing',   'naik pangkat: SET ROLE postgres',       'SET ROLE postgres')
  ) AS t(no, persona, percobaan, sql)
 ORDER BY no;
