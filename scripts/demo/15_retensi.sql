-- Screenshot 15 | Kebijakan retensi: hari ini vs simulasi tahun 2029 (dry-run, tidak menghapus apa pun)
-- Jalankan: docker compose exec -T dw-db psql -U kn_dashboard -d kopinusa_dw < scripts/demo/15_retensi.sql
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
SET ROLE kn_data_steward;
\echo '=== Kebijakan retensi tertulis ==='
SELECT policy_id, data_object, period_label AS masa_simpan, action, legal_basis FROM gov.retention_policy ORDER BY 1;
\echo '=== Dry-run hari ini ==='
SELECT policy_id, action, cutoff AS batas, affected_rows AS terkena FROM gov.apply_retention();
\echo '=== Simulasi: seandainya hari ini 1 Desember 2029 ==='
SELECT policy_id, action, cutoff AS batas, affected_rows AS terkena, note FROM gov.apply_retention(true, '2029-12-01');
RESET ROLE;
\echo '=== Pengaman ==='
SELECT 'kn_data_steward' AS persona, 'eksekusi SUNGGUHAN dengan tanggal simulasi 2029' AS percobaan,
       pg_temp.uji('kn_data_steward', 'SELECT count(*)::text FROM gov.apply_retention(false, ''2029-12-01'')') AS hasil
UNION ALL
SELECT 'kn_marketing', 'menjalankan retensi (bukan wewenangnya)',
       pg_temp.uji('kn_marketing', 'SELECT count(*)::text FROM gov.apply_retention()');
