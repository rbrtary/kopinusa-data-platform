-- Screenshot 11 | Row-Level Security: query SAMA, persona BERBEDA, hasil BERBEDA
-- Jalankan: docker compose exec -T dw-db psql -U kn_dashboard -d kopinusa_dw < scripts/demo/11_rls_manajer.sql
\pset pager off
\pset footer off
\echo '=== Persona: kn_executive (Direktur) -> melihat semua outlet ==='
SET ROLE kn_executive;
SELECT current_user AS persona, outlet_code, count(*) AS hari, sum(trx_count) AS transaksi, sum(gross_revenue) AS pendapatan
  FROM mart.daily_outlet_kpi GROUP BY outlet_code ORDER BY outlet_code;
RESET ROLE;
\echo '=== Persona: mgr_smg02 (Manajer Tembalang) -> query yang sama, hanya SMG02 ==='
SET ROLE mgr_smg02;
SELECT current_user AS persona, outlet_code, count(*) AS hari, sum(trx_count) AS transaksi, sum(gross_revenue) AS pendapatan
  FROM mart.daily_outlet_kpi GROUP BY outlet_code ORDER BY outlet_code;
\echo '=== mgr_smg02 membaca tabel fakta langsung (bukan lewat dashboard) -> tetap dibatasi RLS ==='
SELECT current_user AS persona, o.outlet_code, count(*) AS baris_fakta_terlihat
  FROM dw.fact_transaction f JOIN dw.dim_outlet o USING (outlet_key) GROUP BY o.outlet_code;
RESET ROLE;
\echo '=== Persona: mgr_slo01 (Manajer Slamet Riyadi) -> KPI LIVE hari ini, juga hanya outletnya ==='
SET ROLE mgr_slo01;
SELECT current_user AS persona, outlet_code, trx_count AS transaksi_hari_ini, revenue AS pendapatan_hari_ini,
       last_trx_at::timestamp(0) AS transaksi_terakhir
  FROM rt.v_kpi_today;
RESET ROLE;
