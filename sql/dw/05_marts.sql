-- ============================================================================
-- DATA MART per departemen (BLUEPRINT §9.4) — lapisan "serving" untuk dashboard.
--
-- Pola dua lapis:
--   mart.mv_<nama>  MATERIALIZED VIEW: hasil agregasi disimpan -> dashboard cepat.
--                   Di-refresh oleh pipeline batch (mart.refresh_all()).
--   mart.<nama>     VIEW di atasnya yang menyaring outlet sesuai pengguna
--                   (materialized view tidak mendukung RLS, jadi penyaringan
--                   dilakukan di view ini dengan fungsi yang sama: gov.visible_outlets).
-- Semua KPI mengikuti definisi tunggal BLUEPRINT §11.1.
-- ============================================================================

SET client_min_messages = warning;

-- Versi definisi mart. Jika definisi berubah, naikkan versinya: mart lama dihapus
-- dan dibuat ulang otomatis saat pipeline berikutnya berjalan.
DO $$
BEGIN
    IF coalesce((SELECT version FROM gov.schema_version WHERE component = 'marts'), '') <> 'marts-v1' THEN
        DROP MATERIALIZED VIEW IF EXISTS mart.mv_daily_outlet_kpi, mart.mv_hourly_load,
             mart.mv_menu_engineering, mart.mv_customer_voice, mart.mv_weather_effect,
             mart.mv_revenue_by_channel CASCADE;
        INSERT INTO gov.schema_version (component, version) VALUES ('marts', 'marts-v1')
        ON CONFLICT (component) DO UPDATE SET version = EXCLUDED.version, applied_at = clock_timestamp();
    END IF;
END $$;

-- ---------------------------------------------------------------- 1. KPI harian per outlet
-- Untuk: Direktur, Operasional | Menjawab: BQ2, BQ5, BQ7 (fitur regresi)
CREATE MATERIALIZED VIEW IF NOT EXISTS mart.mv_daily_outlet_kpi AS
WITH t AS (
    SELECT f.date_key, f.outlet_key,
           count(*) FILTER (WHERE NOT f.is_cancelled)                          AS trx_count,
           count(*) FILTER (WHERE f.is_cancelled)                              AS cancelled_count,
           coalesce(sum(f.gross_amount)      FILTER (WHERE NOT f.is_cancelled), 0) AS gross_revenue,
           coalesce(sum(f.discount_amount)   FILTER (WHERE NOT f.is_cancelled), 0) AS discount,
           coalesce(sum(f.commission_amount) FILTER (WHERE NOT f.is_cancelled), 0) AS commission,
           coalesce(sum(f.net_amount)        FILTER (WHERE NOT f.is_cancelled), 0) AS net_revenue,
           count(*) FILTER (WHERE NOT f.is_cancelled AND c.channel_group = 'Delivery') AS delivery_trx,
           avg(f.wait_minutes) FILTER (WHERE NOT f.is_cancelled)               AS avg_wait,
           count(*) FILTER (WHERE NOT f.is_cancelled AND f.wait_minutes > 8)   AS over_sla_trx,
           count(f.wait_minutes) FILTER (WHERE NOT f.is_cancelled)             AS wait_measured_trx
      FROM dw.fact_transaction f
      JOIN dw.dim_channel c USING (channel_key)
     GROUP BY f.date_key, f.outlet_key
), l AS (
    SELECT s.date_key, s.outlet_key,
           coalesce(sum(s.qty) FILTER (WHERE p.temperature = 'Iced'), 0)                    AS iced_qty,
           coalesce(sum(s.qty) FILTER (WHERE p.category IN ('Kopi', 'Non-Kopi')), 0)        AS drink_qty,
           coalesce(sum(s.qty), 0)                                                          AS item_qty
      FROM dw.fact_sales_line s
      JOIN dw.dim_product p USING (product_key)
     WHERE NOT s.is_cancelled
     GROUP BY s.date_key, s.outlet_key
), r AS (
    SELECT date_key, outlet_key,
           count(*)                                              AS review_count,
           avg(rating)                                           AS avg_rating,
           count(*) FILTER (WHERE sentiment_label = 'positif')   AS review_pos,
           count(*) FILTER (WHERE sentiment_label = 'negatif')   AS review_neg,
           count(sentiment_label)                                AS review_with_text
      FROM dw.fact_review
     GROUP BY date_key, outlet_key
), w AS (   -- cuaca selama jam buka outlet
    SELECT o.outlet_key, to_char(wh.full_date, 'YYYYMMDD')::int AS date_key,
           avg(wh.temperature_c)                    AS avg_temp_c,
           max(wh.temperature_c)                    AS max_temp_c,
           sum(wh.precip_mm)                        AS precip_mm,
           count(*) FILTER (WHERE wh.is_raining)    AS rain_hours
      FROM dw.dim_weather_hour wh
      JOIN dw.dim_outlet o ON o.city = wh.city AND wh.hour >= o.open_hour AND wh.hour < o.close_hour
     GROUP BY o.outlet_key, wh.full_date
)
SELECT d.date_key, d.full_date, d.day_name, d.day_of_week, d.is_weekend, d.is_holiday, d.holiday_name,
       d.is_payday_window,
       o.outlet_code, o.outlet_name, o.city,
       t.trx_count, t.cancelled_count, t.gross_revenue, t.discount, t.commission, t.net_revenue,
       round(t.gross_revenue::numeric / nullif(t.trx_count, 0))              AS aov,
       t.delivery_trx,
       round(t.delivery_trx::numeric / nullif(t.trx_count, 0), 4)            AS delivery_share,
       round(t.avg_wait, 2)                                                  AS avg_wait_min,
       round(t.over_sla_trx::numeric / nullif(t.wait_measured_trx, 0), 4)    AS pct_over_sla,
       coalesce(l.item_qty, 0) AS item_qty, coalesce(l.drink_qty, 0) AS drink_qty,
       coalesce(l.iced_qty, 0) AS iced_qty,
       round(l.iced_qty::numeric / nullif(l.drink_qty, 0), 4)                AS iced_share,
       coalesce(r.review_count, 0)                                           AS review_count,
       round(r.avg_rating, 2)                                                AS avg_rating,
       round((r.review_pos - r.review_neg)::numeric / nullif(r.review_with_text, 0), 4) AS sentiment_index,
       round(w.avg_temp_c, 1) AS avg_temp_c, w.max_temp_c, round(w.precip_mm, 1) AS precip_mm, w.rain_hours
  FROM t
  JOIN dw.dim_date d   USING (date_key)
  JOIN dw.dim_outlet o USING (outlet_key)
  LEFT JOIN l USING (date_key, outlet_key)
  LEFT JOIN r USING (date_key, outlet_key)
  LEFT JOIN w USING (date_key, outlet_key);
CREATE UNIQUE INDEX IF NOT EXISTS ux_mv_daily_outlet_kpi ON mart.mv_daily_outlet_kpi (date_key, outlet_code);

-- ---------------------------------------------------------------- 2. Beban per jam
-- Untuk: Operasional | Menjawab: BQ3 (jam sibuk & SLA 8 menit)
CREATE MATERIALIZED VIEW IF NOT EXISTS mart.mv_hourly_load AS
WITH days AS (      -- berapa hari operasional per outlet x hari-dalam-minggu (penyebut rata-rata)
    SELECT f.outlet_key, d.day_of_week, count(DISTINCT f.date_key) AS n_days
      FROM dw.fact_transaction f JOIN dw.dim_date d USING (date_key)
     GROUP BY f.outlet_key, d.day_of_week
)
SELECT o.outlet_code, o.outlet_name, d.day_of_week, min(d.day_name) AS day_name,
       f.hour_key, min(tm.hour_label) AS hour_label, min(tm.daypart) AS daypart,
       min(dy.n_days)                                                          AS n_days,
       count(*)                                                                AS trx_total,
       round(count(*)::numeric / min(dy.n_days), 2)                            AS avg_trx_per_day,
       round(sum(f.gross_amount)::numeric / min(dy.n_days))                    AS avg_revenue_per_day,
       round(avg(f.wait_minutes), 2)                                           AS avg_wait_min,
       round(count(*) FILTER (WHERE f.wait_minutes > 8)::numeric
             / nullif(count(f.wait_minutes), 0), 4)                            AS pct_over_sla
  FROM dw.fact_transaction f
  JOIN dw.dim_date d    USING (date_key)
  JOIN dw.dim_time tm   USING (hour_key)
  JOIN dw.dim_outlet o  USING (outlet_key)
  JOIN days dy ON dy.outlet_key = f.outlet_key AND dy.day_of_week = d.day_of_week
 WHERE NOT f.is_cancelled
 GROUP BY o.outlet_code, o.outlet_name, d.day_of_week, f.hour_key;
CREATE UNIQUE INDEX IF NOT EXISTS ux_mv_hourly_load ON mart.mv_hourly_load (outlet_code, day_of_week, hour_key);

-- ---------------------------------------------------------------- 3. Menu engineering
-- Untuk: Operasional, Marketing | Menjawab: BQ4
-- Matriks Kasavana & Smith: popularitas (menu mix >= 70% x 1/jumlah menu dalam
-- kategori) x kontribusi per unit (>= rata-rata tertimbang kategori).
-- Catatan: data HPP tidak tersedia -> kontribusi diukur dari harga jual rata-rata
-- per unit (asumsi tertulis di laporan). outlet_code 'ALL' = seluruh outlet.
CREATE MATERIALIZED VIEW IF NOT EXISTS mart.mv_menu_engineering AS
WITH s AS (
    SELECT coalesce(o.outlet_code, 'ALL') AS outlet_code, p.product_code,
           min(p.product_name) AS product_name, min(p.category) AS category,
           min(p.temperature) AS temperature, bool_or(p.is_signature) AS is_signature,
           sum(l.qty) AS qty, sum(l.gross_amount) AS revenue
      FROM dw.fact_sales_line l
      JOIN dw.dim_product p USING (product_key)
      JOIN dw.dim_outlet o  USING (outlet_key)
     WHERE NOT l.is_cancelled
     GROUP BY GROUPING SETS ((o.outlet_code, p.product_code), (p.product_code))
), m AS (
    SELECT s.*,
           s.qty::numeric / sum(s.qty) OVER w                AS menu_mix,
           0.7 / count(*) OVER w                             AS popularity_threshold,
           s.revenue::numeric / nullif(s.qty, 0)             AS avg_unit_price,
           sum(s.revenue) OVER w / nullif(sum(s.qty) OVER w, 0) AS category_avg_price,
           s.revenue::numeric / sum(s.revenue) OVER (PARTITION BY s.outlet_code) AS revenue_share
      FROM s
    WINDOW w AS (PARTITION BY s.outlet_code, s.category)
)
SELECT outlet_code, product_code, product_name,
       product_name || CASE WHEN temperature IN ('Hot', 'Iced') THEN ' (' || temperature || ')' ELSE '' END
           AS display_name,                      -- varian Hot/Iced adalah SKU berbeda dengan nama sama
       category, temperature, is_signature, qty, revenue,
       round(menu_mix, 4) AS menu_mix, round(popularity_threshold, 4) AS popularity_threshold,
       round(avg_unit_price) AS avg_unit_price, round(category_avg_price) AS category_avg_price,
       round(revenue_share, 4) AS revenue_share,
       CASE WHEN menu_mix >= popularity_threshold AND avg_unit_price >= category_avg_price THEN 'Star'
            WHEN menu_mix >= popularity_threshold                                         THEN 'Plowhorse'
            WHEN avg_unit_price >= category_avg_price                                     THEN 'Puzzle'
            ELSE 'Dog' END AS menu_class
  FROM m;
CREATE UNIQUE INDEX IF NOT EXISTS ux_mv_menu_engineering ON mart.mv_menu_engineering (outlet_code, product_code);

-- ---------------------------------------------------------------- 4. Suara pelanggan (HYBRID)
-- Untuk: Marketing & CX | Menjawab: BQ6
-- Menggabungkan data TIDAK terstruktur (teks ulasan -> sentimen & aspek) dengan data
-- TERSTRUKTUR (waktu tunggu dari POS) pada outlet & minggu yang sama.
CREATE MATERIALIZED VIEW IF NOT EXISTS mart.mv_customer_voice AS
WITH rv AS (
    SELECT o.outlet_code, o.outlet_name, date_trunc('week', d.full_date)::date AS week_start,
           count(*)                                                    AS review_count,
           count(r.sentiment_label)                                    AS review_with_text,
           avg(r.rating)                                               AS avg_rating,
           count(*) FILTER (WHERE r.sentiment_label = 'positif')       AS pos,
           count(*) FILTER (WHERE r.sentiment_label = 'negatif')       AS neg,
           count(*) FILTER (WHERE r.asp_rasa = -1)        AS c_rasa,
           count(*) FILTER (WHERE r.asp_harga = -1)       AS c_harga,
           count(*) FILTER (WHERE r.asp_pelayanan = -1)   AS c_pelayanan,
           count(*) FILTER (WHERE r.asp_kecepatan = -1)   AS c_kecepatan,
           count(*) FILTER (WHERE r.asp_suasana = -1)     AS c_suasana,
           count(*) FILTER (WHERE r.asp_kebersihan = -1)  AS c_kebersihan
      FROM dw.fact_review r
      JOIN dw.dim_date d   USING (date_key)
      JOIN dw.dim_outlet o USING (outlet_key)
     GROUP BY o.outlet_code, o.outlet_name, date_trunc('week', d.full_date)
), ops AS (
    SELECT o.outlet_code, date_trunc('week', d.full_date)::date AS week_start,
           count(*) FILTER (WHERE NOT f.is_cancelled)              AS trx_count,
           avg(f.wait_minutes) FILTER (WHERE NOT f.is_cancelled)   AS avg_wait,
           count(*) FILTER (WHERE NOT f.is_cancelled AND f.wait_minutes > 8)::numeric
               / nullif(count(f.wait_minutes) FILTER (WHERE NOT f.is_cancelled), 0) AS pct_over_sla
      FROM dw.fact_transaction f
      JOIN dw.dim_date d   USING (date_key)
      JOIN dw.dim_outlet o USING (outlet_key)
     GROUP BY o.outlet_code, date_trunc('week', d.full_date)
)
SELECT rv.outlet_code, rv.outlet_name, rv.week_start,
       rv.review_count, rv.review_with_text,
       round(rv.avg_rating, 2)                                                AS avg_rating,
       round(rv.pos::numeric / nullif(rv.review_with_text, 0), 4)             AS pct_positive,
       round(rv.neg::numeric / nullif(rv.review_with_text, 0), 4)             AS pct_negative,
       round((rv.pos - rv.neg)::numeric / nullif(rv.review_with_text, 0), 4)  AS sentiment_index,
       rv.c_rasa, rv.c_harga, rv.c_pelayanan, rv.c_kecepatan, rv.c_suasana, rv.c_kebersihan,
       round(rv.c_rasa::numeric       / rv.review_count, 4) AS complaint_rate_rasa,
       round(rv.c_harga::numeric      / rv.review_count, 4) AS complaint_rate_harga,
       round(rv.c_pelayanan::numeric  / rv.review_count, 4) AS complaint_rate_pelayanan,
       round(rv.c_kecepatan::numeric  / rv.review_count, 4) AS complaint_rate_kecepatan,
       round(rv.c_suasana::numeric    / rv.review_count, 4) AS complaint_rate_suasana,
       round(rv.c_kebersihan::numeric / rv.review_count, 4) AS complaint_rate_kebersihan,
       ops.trx_count, round(ops.avg_wait, 2) AS avg_wait_min, round(ops.pct_over_sla, 4) AS pct_over_sla
  FROM rv
  LEFT JOIN ops USING (outlet_code, week_start);
CREATE UNIQUE INDEX IF NOT EXISTS ux_mv_customer_voice ON mart.mv_customer_voice (outlet_code, week_start);

-- ---------------------------------------------------------------- 5. Efek cuaca
-- Untuk: Direktur, Purchasing | Menjawab: BQ5
-- Satuan analisis = 1 jam buka outlet (termasuk jam tanpa transaksi), dikelompokkan
-- menurut hujan/tidak dan rentang suhu. outlet_code 'ALL' = seluruh outlet.
CREATE MATERIALIZED VIEW IF NOT EXISTS mart.mv_weather_effect AS
WITH slot AS (
    SELECT o.outlet_key, o.outlet_code, wh.weather_hour_key, wh.city, wh.full_date, wh.hour,
           wh.is_raining,
           CASE WHEN wh.temperature_c < 26 THEN '1. < 26°C'
                WHEN wh.temperature_c < 28 THEN '2. 26–28°C'
                WHEN wh.temperature_c < 30 THEN '3. 28–30°C'
                WHEN wh.temperature_c < 32 THEN '4. 30–32°C'
                ELSE '5. ≥ 32°C' END AS temp_band
      FROM dw.dim_weather_hour wh
      JOIN dw.dim_outlet o ON o.city = wh.city AND wh.hour >= o.open_hour AND wh.hour < o.close_hour
     WHERE wh.full_date BETWEEN (SELECT min(full_date) FROM dw.dim_date d
                                   JOIN dw.fact_transaction f USING (date_key))
                            AND (SELECT max(full_date) FROM dw.dim_date d
                                   JOIN dw.fact_transaction f USING (date_key) WHERE f.load_path = 'batch')
), trx AS (
    SELECT f.outlet_key, f.weather_hour_key,
           count(*) AS trx, sum(f.gross_amount) AS revenue,
           count(*) FILTER (WHERE c.channel_group = 'Delivery') AS delivery_trx
      FROM dw.fact_transaction f JOIN dw.dim_channel c USING (channel_key)
     WHERE NOT f.is_cancelled AND f.weather_hour_key IS NOT NULL
     GROUP BY f.outlet_key, f.weather_hour_key
), item AS (
    SELECT l.outlet_key, d.full_date, l.hour_key,
           coalesce(sum(l.qty) FILTER (WHERE p.temperature = 'Iced'), 0)             AS iced_qty,
           coalesce(sum(l.qty) FILTER (WHERE p.category IN ('Kopi', 'Non-Kopi')), 0) AS drink_qty
      FROM dw.fact_sales_line l
      JOIN dw.dim_product p USING (product_key)
      JOIN dw.dim_date d USING (date_key)
     WHERE NOT l.is_cancelled
     GROUP BY l.outlet_key, d.full_date, l.hour_key
), g AS (
    SELECT coalesce(s.outlet_code, 'ALL') AS outlet_code, s.is_raining, s.temp_band,
           count(*)                         AS open_hours,
           coalesce(sum(t.trx), 0)          AS trx,
           coalesce(sum(t.revenue), 0)      AS revenue,
           coalesce(sum(t.delivery_trx), 0) AS delivery_trx,
           coalesce(sum(i.iced_qty), 0)     AS iced_qty,
           coalesce(sum(i.drink_qty), 0)    AS drink_qty
      FROM slot s
      LEFT JOIN trx t  ON t.outlet_key = s.outlet_key AND t.weather_hour_key = s.weather_hour_key
      LEFT JOIN item i ON i.outlet_key = s.outlet_key AND i.full_date = s.full_date AND i.hour_key = s.hour
     GROUP BY GROUPING SETS ((s.outlet_code, s.is_raining, s.temp_band), (s.is_raining, s.temp_band))
)
SELECT g.*,
       round(trx::numeric / open_hours, 3)                    AS avg_trx_per_hour,
       round(revenue::numeric / open_hours)                   AS avg_revenue_per_hour,
       round(delivery_trx::numeric / nullif(trx, 0), 4)       AS delivery_share,
       round(iced_qty::numeric / nullif(drink_qty, 0), 4)     AS iced_share
  FROM g;
CREATE UNIQUE INDEX IF NOT EXISTS ux_mv_weather_effect ON mart.mv_weather_effect (outlet_code, is_raining, temp_band);

-- ---------------------------------------------------------------- 6. Pendapatan per kanal
-- Untuk: Keuangan | Menjawab: BQ2 (kanal), biaya komisi ojol
CREATE MATERIALIZED VIEW IF NOT EXISTS mart.mv_revenue_by_channel AS
SELECT d.date_key, d.full_date, date_trunc('month', d.full_date)::date AS month,
       o.outlet_code, o.outlet_name, c.channel_code, c.channel_name, c.channel_group, c.commission_rate,
       count(*)                                       AS trx_count,
       sum(f.gross_amount)                            AS gross_revenue,
       sum(f.discount_amount)                         AS discount,
       sum(f.commission_amount)                       AS commission,
       sum(f.net_amount)                              AS net_revenue
  FROM dw.fact_transaction f
  JOIN dw.dim_date d    USING (date_key)
  JOIN dw.dim_outlet o  USING (outlet_key)
  JOIN dw.dim_channel c USING (channel_key)
 WHERE NOT f.is_cancelled
 GROUP BY d.date_key, d.full_date, o.outlet_code, o.outlet_name, c.channel_code, c.channel_name,
          c.channel_group, c.commission_rate;
CREATE UNIQUE INDEX IF NOT EXISTS ux_mv_revenue_by_channel ON mart.mv_revenue_by_channel (date_key, outlet_code, channel_code);

-- ---------------------------------------------------------------- VIEW tersaring (yang dibaca pengguna)
DO $$
DECLARE m text;
BEGIN
    FOREACH m IN ARRAY ARRAY['daily_outlet_kpi', 'hourly_load', 'menu_engineering',
                             'customer_voice', 'weather_effect', 'revenue_by_channel'] LOOP
        EXECUTE format('CREATE OR REPLACE VIEW mart.%I WITH (security_barrier) AS '
                       'SELECT * FROM mart.%I WHERE outlet_code = ANY ((SELECT gov.visible_outlets(current_user))::text[])',
                       m, 'mv_' || m);
    END LOOP;
END $$;

-- Refresh semua mart. CONCURRENTLY: dashboard tetap bisa membaca selama refresh.
-- SECURITY DEFINER: akun pipeline cukup punya hak EXECUTE, tidak perlu jadi pemilik.
CREATE OR REPLACE FUNCTION mart.refresh_all()
RETURNS TABLE (mart_name TEXT, row_count BIGINT, duration_ms NUMERIC)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE m TEXT; t0 TIMESTAMPTZ;
BEGIN
    FOREACH m IN ARRAY ARRAY['mv_daily_outlet_kpi', 'mv_hourly_load', 'mv_menu_engineering',
                             'mv_customer_voice', 'mv_weather_effect', 'mv_revenue_by_channel'] LOOP
        t0 := clock_timestamp();
        EXECUTE format('REFRESH MATERIALIZED VIEW CONCURRENTLY mart.%I', m);
        mart_name := m;
        EXECUTE format('SELECT count(*) FROM mart.%I', m) INTO row_count;
        duration_ms := round(extract(epoch FROM clock_timestamp() - t0)::numeric * 1000, 1);
        RETURN NEXT;
    END LOOP;
END $$;
