-- Screenshot 17 | Data mart: rekonsiliasi dengan fakta (harus selisih 0) + jawaban pertanyaan bisnis
-- Jalankan: docker compose exec -T dw-db psql -U kn_dashboard -d kopinusa_dw < scripts/demo/17_data_mart.sql
\pset pager off
\pset footer off
SET ROLE kn_executive;
-- Mart adalah hasil batch (di-refresh di akhir setiap batch). Transaksi realtime yang masuk
-- SETELAH refresh terakhir belum ada di mart: itu wilayah speed layer (rt.v_kpi_today).
-- Jadi rekonsiliasi membandingkan mart dengan fakta sampai saat refresh terakhir.
SELECT max(started_at) AS batas, to_char(max(started_at) AT TIME ZONE 'Asia/Jakarta', 'DD-MM-YYYY HH24:MI:SS') || ' WIB' AS batas_teks FROM gov.etl_step_log WHERE step = 'refresh_marts' AND finished_at IS NOT NULL \gset
\echo '=== Rekonsiliasi mart vs tabel fakta, batas = refresh mart terakhir:' :batas_teks '==='
WITH f AS (SELECT * FROM dw.fact_transaction WHERE NOT is_cancelled AND trx_ts <= :'batas'::timestamptz),
     l AS (SELECT l.* FROM dw.fact_sales_line l JOIN f USING (source_system, source_trx_id))
SELECT cek, mart, fakta, mart - fakta AS selisih FROM (
  SELECT 1 AS no, 'pendapatan kotor' AS cek, (SELECT sum(gross_revenue) FROM mart.daily_outlet_kpi) AS mart,
         (SELECT sum(gross_amount) FROM f) AS fakta
  UNION ALL SELECT 2, 'jumlah transaksi', (SELECT sum(trx_count) FROM mart.daily_outlet_kpi), (SELECT count(*) FROM f)
  UNION ALL SELECT 3, 'pendapatan bersih (kanal)', (SELECT sum(net_revenue) FROM mart.revenue_by_channel),
         (SELECT sum(net_amount) FROM f)
  UNION ALL SELECT 4, 'qty item (menu)', (SELECT sum(qty) FROM mart.menu_engineering WHERE outlet_code = 'ALL'),
         (SELECT sum(qty) FROM l)
  UNION ALL SELECT 5, 'jumlah ulasan', (SELECT sum(review_count) FROM mart.customer_voice),
         (SELECT count(*) FROM dw.fact_review)) x ORDER BY no;
\echo '=== Speed layer: transaksi realtime SETELAH refresh terakhir (masuk mart pada batch berikutnya) ==='
SELECT count(*) AS transaksi, coalesce(sum(gross_amount), 0) AS pendapatan_kotor,
       min(trx_ts)::timestamp(0) AS pertama, max(trx_ts)::timestamp(0) AS terakhir
  FROM dw.fact_transaction WHERE NOT is_cancelled AND trx_ts > :'batas'::timestamptz;
\echo '=== BQ3: slot jam dengan pelanggaran SLA 8 menit tertinggi ==='
SELECT outlet_code, day_name AS hari, hour_label AS jam, avg_trx_per_day AS trx_per_hari, avg_wait_min AS tunggu_menit,
       round(pct_over_sla * 100, 1) AS persen_lewat_sla
  FROM mart.hourly_load WHERE pct_over_sla IS NOT NULL ORDER BY pct_over_sla DESC LIMIT 5;
\echo '=== BQ6 (hybrid): keluhan per aspek dari teks ulasan + waktu tunggu dari POS ==='
SELECT outlet_code, sum(review_count) AS ulasan, round(avg(avg_rating), 2) AS rating,
       round(100.0 * sum(c_kecepatan) / sum(review_count), 1) AS "% keluh kecepatan",
       round(100.0 * sum(c_kebersihan) / sum(review_count), 1) AS "% keluh kebersihan",
       round(100.0 * sum(c_harga) / sum(review_count), 1) AS "% keluh harga",
       round(avg(avg_wait_min), 2) AS tunggu_menit
  FROM mart.customer_voice GROUP BY outlet_code ORDER BY outlet_code;
\echo '=== BQ5: hujan & suhu vs porsi delivery dan minuman dingin (semua outlet) ==='
SELECT CASE WHEN is_raining THEN 'hujan' ELSE 'tidak hujan' END AS kondisi, temp_band AS suhu, open_hours AS jam_buka,
       avg_trx_per_hour AS trx_per_jam, round(delivery_share * 100, 1) AS "% delivery", round(iced_share * 100, 1) AS "% iced"
  FROM mart.weather_effect WHERE outlet_code = 'ALL' ORDER BY is_raining, temp_band;
RESET ROLE;
