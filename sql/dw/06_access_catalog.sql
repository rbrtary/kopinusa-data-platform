-- ============================================================================
-- Hak akses (GRANT) + isi katalog metadata. Dijalankan terakhir, setelah semua
-- objek ada. Hak dicabut dulu lalu diberikan ulang -> hasil akhirnya selalu
-- sama persis dengan berkas ini (deterministik & bisa diaudit).
-- ============================================================================

SET client_min_messages = warning;

-- ---------------------------------------------------------------- 1. RESET HAK
DO $$
DECLARE r text; s text;
BEGIN
    FOREACH r IN ARRAY ARRAY['kn_base', 'kn_executive', 'kn_outlet_manager', 'kn_marketing', 'kn_finance',
                             'kn_data_steward', 'kn_etl', 'kn_auditor', 'kn_dashboard'] LOOP
        FOREACH s IN ARRAY ARRAY['staging', 'ref', 'dw', 'mart', 'rt', 'gov', 'secure'] LOOP
            EXECUTE format('REVOKE ALL ON ALL TABLES IN SCHEMA %I FROM %I', s, r);
            EXECUTE format('REVOKE ALL ON ALL SEQUENCES IN SCHEMA %I FROM %I', s, r);
            EXECUTE format('REVOKE ALL ON SCHEMA %I FROM %I', s, r);
        END LOOP;
    END LOOP;
END $$;

-- Fungsi sensitif tidak boleh dipanggil sembarang orang (bawaan PostgreSQL: PUBLIC boleh)
REVOKE EXECUTE ON FUNCTION gov.read_customer_pii(TEXT, TEXT)      FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION gov.forget_customer(TEXT, TEXT)        FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION gov.apply_retention(BOOLEAN, DATE)     FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION mart.refresh_all()                     FROM PUBLIC;

-- ---------------------------------------------------------------- 2. HAK PER ROLE
-- kn_base: semua persona boleh melihat kualitas data, katalog, lineage, kebijakan
GRANT USAGE ON SCHEMA gov TO kn_base;
GRANT SELECT ON gov.dq_rule, gov.dq_result, gov.etl_run, gov.etl_step_log, gov.data_domain,
                gov.data_catalog, gov.column_classification, gov.retention_policy,
                gov.access_policy, gov.schema_version TO kn_base;

-- kn_executive: seluruh DW (tanpa PII asli) + semua mart + monitor realtime
GRANT USAGE ON SCHEMA dw, mart, rt TO kn_executive;
GRANT SELECT ON ALL TABLES IN SCHEMA dw TO kn_executive;
GRANT SELECT ON mart.daily_outlet_kpi, mart.hourly_load, mart.menu_engineering, mart.customer_voice,
                mart.weather_effect, mart.revenue_by_channel TO kn_executive;
GRANT SELECT ON rt.v_kpi_today, rt.alert, rt.event_log TO kn_executive;

-- kn_outlet_manager: data penjualan & ulasan, tetapi baris dibatasi RLS ke outletnya
GRANT USAGE ON SCHEMA dw, mart, rt TO kn_outlet_manager;
GRANT SELECT ON dw.fact_transaction, dw.fact_sales_line, dw.fact_review, dw.review_text,
                dw.dim_date, dw.dim_time, dw.dim_outlet, dw.dim_product, dw.dim_channel,
                dw.dim_payment, dw.dim_weather_hour, dw.dim_review_platform TO kn_outlet_manager;
GRANT SELECT ON mart.daily_outlet_kpi, mart.hourly_load, mart.menu_engineering, mart.customer_voice,
                mart.weather_effect, mart.revenue_by_channel TO kn_outlet_manager;
GRANT SELECT ON rt.v_kpi_today, rt.alert TO kn_outlet_manager;

-- kn_marketing: ulasan, sentimen, pelanggan termasking
GRANT USAGE ON SCHEMA dw, mart TO kn_marketing;
GRANT SELECT ON dw.fact_review, dw.review_text, dw.dim_review_platform, dw.dim_date, dw.dim_time,
                dw.dim_outlet, dw.dim_product, dw.v_customer_masked TO kn_marketing;
GRANT SELECT ON mart.customer_voice, mart.menu_engineering, mart.daily_outlet_kpi TO kn_marketing;

-- kn_finance: fakta penjualan & pendapatan per kanal (tanpa data pelanggan)
GRANT USAGE ON SCHEMA dw, mart TO kn_finance;
GRANT SELECT ON dw.fact_transaction, dw.fact_sales_line, dw.dim_date, dw.dim_time, dw.dim_outlet,
                dw.dim_product, dw.dim_channel, dw.dim_payment TO kn_finance;
GRANT SELECT ON mart.revenue_by_channel, mart.daily_outlet_kpi, mart.menu_engineering TO kn_finance;

-- kn_data_steward: baca semua (kecuali PII mentah), kelola antrean MDM, aturan DQ, katalog, alias;
-- PII hanya lewat fungsi yang mencatat alasan akses
GRANT USAGE ON SCHEMA staging, ref, dw, mart, rt, gov TO kn_data_steward;
GRANT SELECT ON ALL TABLES IN SCHEMA staging, ref, dw, mart, rt, gov TO kn_data_steward;
GRANT UPDATE ON gov.mdm_review_queue, gov.dq_rule, gov.data_catalog, gov.column_classification TO kn_data_steward;
GRANT INSERT, UPDATE ON ref.product_alias, ref.outlet_alias TO kn_data_steward;
GRANT EXECUTE ON FUNCTION gov.read_customer_pii(TEXT, TEXT), gov.forget_customer(TEXT, TEXT),
                          gov.apply_retention(BOOLEAN, DATE) TO kn_data_steward;

-- kn_etl: akun layanan pipeline (tulis ke staging/ref/dw/rt, log tata kelola)
GRANT USAGE ON SCHEMA staging, ref, dw, mart, rt, gov, secure TO kn_etl;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA staging, ref, dw, rt TO kn_etl;
GRANT SELECT, INSERT, UPDATE ON secure.customer_pii TO kn_etl;
GRANT SELECT, INSERT, UPDATE ON gov.etl_run, gov.etl_step_log, gov.dq_rule, gov.dq_result, gov.quarantine_log,
                                gov.mdm_review_queue, gov.etl_watermark, gov.etl_file_log TO kn_etl;
GRANT SELECT ON gov.erasure_register, gov.user_outlet_access TO kn_etl;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA dw, rt, gov TO kn_etl;
GRANT EXECUTE ON FUNCTION mart.refresh_all(), gov.apply_retention(BOOLEAN, DATE) TO kn_etl;

-- kn_auditor: hanya membaca jejak & kebijakan; tidak punya hak ubah apa pun
GRANT SELECT ON gov.audit_log, gov.retention_log, gov.erasure_register, gov.user_outlet_access TO kn_auditor;

-- Catatan: gov.audit_log tidak diberi hak UPDATE/DELETE ke role mana pun -> append-only.

-- ---------------------------------------------------------------- 3. DOMAIN & PERAN (People)
INSERT INTO gov.data_domain AS d VALUES
 ('SALES',    'Penjualan',               'Manajer Operasional',   'Data Analyst (BI)', 'Data Engineer',
  'Transaksi dan item penjualan dari POS modern, POS lama (Excel), dan platform delivery'),
 ('PRODUCT',  'Produk (master)',         'Manajer Operasional',   'Data Analyst (BI)', 'Data Engineer',
  'Daftar menu, harga berlaku (SCD2), dan alias nama produk hasil MDM'),
 ('CHANNEL',  'Kanal & keuangan',        'Manajer Keuangan',      'Data Analyst (BI)', 'Data Engineer',
  'Kanal penjualan, komisi platform delivery, pendapatan kotor/bersih'),
 ('CUSTOMER', 'Pelanggan & ulasan',      'Manajer Marketing & CX', 'Data Analyst (BI)', 'Data Engineer',
  'Golden record pelanggan, PII terpisah, ulasan & hasil analisis sentimen'),
 ('EXTERNAL', 'Referensi eksternal',     'Head of Data',          'Data Analyst (BI)', 'Data Engineer',
  'Cuaca per jam (Open-Meteo) dan kalender libur nasional'),
 ('PLATFORM', 'Operasional platform data', 'Head of Data',        'Data Analyst (BI)', 'Data Engineer',
  'Lineage ETL, skor kualitas data, log realtime, audit, dan kebijakan tata kelola')
ON CONFLICT (domain_code) DO UPDATE SET domain_name = EXCLUDED.domain_name, data_owner = EXCLUDED.data_owner,
    data_steward = EXCLUDED.data_steward, data_custodian = EXCLUDED.data_custodian,
    description = EXCLUDED.description;

-- ---------------------------------------------------------------- 4. KATALOG (tingkat objek)
INSERT INTO gov.data_catalog AS c VALUES
 -- referensi / master
 ('ref', 'outlet_master',  'table', 'SALES',    'reference', 'Master 6 outlet KopiNusa (kota, tipe area, sistem POS, jam buka)', '1 baris = 1 outlet', 'Internal', 'S1 pos.outlet', 'tiap batch', NULL),
 ('ref', 'product_master', 'table', 'PRODUCT',  'reference', 'Master 30 menu (kategori, suhu sajian, signature)', '1 baris = 1 SKU', 'Internal', 'S1 pos.product', 'tiap batch', NULL),
 ('ref', 'product_price',  'table', 'PRODUCT',  'reference', 'Riwayat harga menu (berlaku dari-sampai)', '1 baris = 1 SKU x periode harga', 'Internal', 'S1 pos.product_price_history', 'tiap batch', NULL),
 ('ref', 'product_alias',  'table', 'PRODUCT',  'reference', 'Alias nama produk yang disetujui Data Steward (MDM)', '1 baris = 1 alias', 'Internal', 'data/external/reference/product_alias_curated.csv', 'saat ada kurasi', NULL),
 ('ref', 'outlet_alias',   'table', 'SALES',    'reference', 'Alias nama outlet di ulasan & delivery (MDM)', '1 baris = 1 alias', 'Internal', 'data/external/reference/outlet_alias_curated.csv', 'saat ada kurasi', NULL),
 ('ref', 'holiday',        'table', 'EXTERNAL', 'reference', 'Libur nasional & cuti bersama 2026 (SKB 3 Menteri)', '1 baris = 1 tanggal', 'Publik', 'data/external/reference/libur_nasional_2026.csv', 'tahunan', NULL),
 -- inti DW
 ('dw', 'dim_date',            'table', 'EXTERNAL', 'core DW', 'Dimensi tanggal + penanda akhir pekan, libur, masa gajian', '1 baris = 1 tanggal', 'Publik', 'dibangkitkan + ref.holiday', 'tiap batch', NULL),
 ('dw', 'dim_time',            'table', 'PLATFORM', 'core DW', 'Dimensi jam (0-23) dan bagian hari', '1 baris = 1 jam', 'Publik', 'dibangkitkan', 'statis', NULL),
 ('dw', 'dim_outlet',          'table', 'SALES',    'core DW', 'Dimensi outlet (RLS: manajer hanya melihat outletnya)', '1 baris = 1 outlet', 'Internal', 'ref.outlet_master', 'tiap batch', NULL),
 ('dw', 'dim_product',         'table', 'PRODUCT',  'core DW', 'Dimensi produk SCD Type 2 (versi baru saat harga berubah 1 Agustus 2026)', '1 baris = 1 SKU x versi harga', 'Internal', 'ref.product_master + ref.product_price', 'tiap batch', NULL),
 ('dw', 'dim_channel',         'table', 'CHANNEL',  'core DW', 'Kanal penjualan dan tarif komisi platform', '1 baris = 1 kanal', 'Internal', 'konfigurasi pipeline', 'statis', NULL),
 ('dw', 'dim_payment',         'table', 'CHANNEL',  'core DW', 'Metode pembayaran', '1 baris = 1 metode', 'Internal', 'konfigurasi pipeline', 'statis', NULL),
 ('dw', 'dim_customer',        'table', 'CUSTOMER', 'core DW', 'Golden record pelanggan hasil MDM; hanya hash nomor HP (pseudonim), tanpa PII', '1 baris = 1 pelanggan unik', 'Rahasia', 'S1 pos.member + nomor HP di S2 (MDM)', 'tiap batch', 'RP03'),
 ('dw', 'dim_weather_hour',    'table', 'EXTERNAL', 'core DW', 'Cuaca per jam per kota (suhu, kelembapan, hujan)', '1 baris = 1 kota x tanggal x jam', 'Publik', 'S5 Open-Meteo archive API', 'tiap batch', NULL),
 ('dw', 'dim_review_platform', 'table', 'CUSTOMER', 'core DW', 'Platform asal ulasan', '1 baris = 1 platform', 'Publik', 'S4 MongoDB', 'statis', NULL),
 ('dw', 'fact_transaction',    'table', 'SALES',    'core DW', 'Fakta transaksi/pesanan dari semua kanal (batch + realtime)', '1 baris = 1 transaksi', 'Internal', 'S1 POS, S2 Excel, S3 GoFood/GrabFood; realtime dari pos.event_outbox', 'harian + realtime', 'RP01'),
 ('dw', 'fact_sales_line',     'table', 'SALES',    'core DW', 'Fakta item penjualan', '1 baris = 1 item dalam 1 transaksi', 'Internal', 'S1, S2, S3', 'harian + realtime', 'RP01'),
 ('dw', 'fact_review',         'table', 'CUSTOMER', 'core DW', 'Fakta ulasan: rating, skor sentimen, aspek (-1/0/1) hasil NLP', '1 baris = 1 ulasan', 'Internal', 'S4 MongoDB kopinusa_cx.reviews + pipeline/nlp.py', 'harian', NULL),
 ('dw', 'review_text',         'table', 'CUSTOMER', 'core DW', 'Teks ulasan asli & bersih (data tidak terstruktur)', '1 baris = 1 ulasan', 'Rahasia', 'S4 MongoDB', 'harian', 'RP04'),
 ('dw', 'v_customer_masked',   'view',  'CUSTOMER', 'core DW', 'Pelanggan dengan PII termasking (nama, HP, email)', '1 baris = 1 pelanggan', 'Internal', 'dw.dim_customer + secure.customer_pii', 'langsung', NULL),
 ('secure', 'customer_pii',    'table', 'CUSTOMER', 'secure',  'PII asli pelanggan; dibaca hanya via gov.read_customer_pii (tercatat)', '1 baris = 1 pelanggan', 'PII', 'S1 pos.member', 'tiap batch', 'RP03'),
 -- data mart
 ('mart', 'daily_outlet_kpi',   'view', 'SALES',    'mart', 'KPI harian per outlet: pendapatan, AOV, waktu tunggu, porsi delivery & minuman dingin, rating, sentimen, cuaca', '1 baris = 1 outlet x tanggal', 'Internal', 'dw.fact_* + dim_weather_hour', 'tiap batch', NULL),
 ('mart', 'hourly_load',        'view', 'SALES',    'mart', 'Rata-rata transaksi & waktu tunggu per outlet x hari x jam (jam sibuk, SLA 8 menit)', '1 baris = 1 outlet x hari x jam', 'Internal', 'dw.fact_transaction', 'tiap batch', NULL),
 ('mart', 'menu_engineering',   'view', 'PRODUCT',  'mart', 'Klasifikasi menu Star/Plowhorse/Puzzle/Dog per outlet & keseluruhan', '1 baris = 1 outlet x menu', 'Internal', 'dw.fact_sales_line + dim_product', 'tiap batch', NULL),
 ('mart', 'customer_voice',     'view', 'CUSTOMER', 'mart', 'Sentimen & tingkat keluhan per aspek per outlet per minggu, digabung waktu tunggu (hybrid)', '1 baris = 1 outlet x minggu', 'Internal', 'dw.fact_review + dw.fact_transaction', 'tiap batch', NULL),
 ('mart', 'weather_effect',     'view', 'EXTERNAL', 'mart', 'Penjualan per jam buka menurut hujan & rentang suhu', '1 baris = 1 outlet x hujan x rentang suhu', 'Internal', 'dw.dim_weather_hour + dw.fact_*', 'tiap batch', NULL),
 ('mart', 'revenue_by_channel', 'view', 'CHANNEL',  'mart', 'Pendapatan kotor, diskon, komisi, bersih per kanal', '1 baris = 1 outlet x tanggal x kanal', 'Internal', 'dw.fact_transaction + dim_channel', 'tiap batch', NULL),
 -- speed layer
 ('rt', 'v_kpi_today', 'view',  'SALES',    'speed layer', 'KPI hari ini per outlet langsung dari fakta (realtime)', '1 baris = 1 outlet', 'Internal', 'dw.fact_transaction', 'langsung', NULL),
 ('rt', 'event_log',   'table', 'PLATFORM', 'speed layer', 'Log tiap event realtime: latensi notifikasi & ujung-ke-ujung', '1 baris = 1 event', 'Internal', 'realtime/processor.py', 'realtime', 'RP05'),
 ('rt', 'alert',       'table', 'SALES',    'speed layer', 'Peringatan realtime (transaksi tidak valid, dll.)', '1 baris = 1 alert', 'Internal', 'realtime/processor.py', 'realtime', NULL),
 ('rt', 'batch_correction', 'table', 'PLATFORM', 'speed layer', 'Transaksi realtime yang dikoreksi (dihapus) batch layer karena ditolak/dobel', '1 baris = 1 transaksi', 'Internal', 'pipeline/batch.py reconcile_speed_layer', 'tiap batch', NULL),
 -- tata kelola
 ('gov', 'dq_rule',          'table', 'PLATFORM', 'governance', '20 aturan kualitas data di 6 dimensi', '1 baris = 1 aturan', 'Internal', 'pipeline/quality.py', 'tiap batch', NULL),
 ('gov', 'dq_result',        'table', 'PLATFORM', 'governance', 'Skor DQ per aturan x sumber x tahap (raw vs clean)', '1 baris = 1 run x aturan x sumber x tahap', 'Internal', 'pipeline/quality.py', 'tiap batch', NULL),
 ('gov', 'etl_run',          'table', 'PLATFORM', 'governance', 'Lineage: satu eksekusi pipeline', '1 baris = 1 run', 'Internal', 'pipeline/common.py RunLog', 'tiap batch', NULL),
 ('gov', 'etl_step_log',     'table', 'PLATFORM', 'governance', 'Lineage: sumber -> target per langkah, baris masuk/keluar/ditolak', '1 baris = 1 langkah', 'Internal', 'pipeline/common.py RunLog', 'tiap batch', NULL),
 ('gov', 'quarantine_log',   'table', 'PLATFORM', 'governance', 'Baris yang ditolak aturan kualitas kritis + alasannya', '1 baris = 1 record ditolak', 'Rahasia', 'pipeline/batch.py', 'tiap batch', 'RP07'),
 ('gov', 'mdm_review_queue', 'table', 'PRODUCT',  'governance', 'Antrean pencocokan nama yang perlu keputusan Data Steward', '1 baris = 1 alias', 'Internal', 'pipeline/mdm.py', 'tiap batch', NULL),
 ('gov', 'audit_log',        'table', 'PLATFORM', 'governance', 'Jejak perubahan master, kebijakan, PII (append-only)', '1 baris = 1 perubahan/akses', 'Rahasia', 'trigger gov.fn_audit', 'langsung', 'RP06'),
 ('gov', 'erasure_register', 'table', 'CUSTOMER', 'governance', 'Daftar hash pelanggan yang datanya dihapus (UU PDP); mencegah dimuat ulang', '1 baris = 1 subjek data', 'Rahasia', 'gov.forget_customer / gov.apply_retention', 'saat ada permintaan', NULL),
 ('gov', 'retention_policy', 'table', 'PLATFORM', 'governance', 'Kebijakan masa simpan & tindakannya', '1 baris = 1 kebijakan', 'Internal', 'sql/dw/04_governance.sql', 'statis', NULL),
 ('gov', 'access_policy',    'table', 'PLATFORM', 'governance', 'Kebijakan akses tertulis per role', '1 baris = 1 role', 'Internal', 'sql/dw/06_access_catalog.sql', 'statis', NULL),
 ('gov', 'user_outlet_access', 'table', 'SALES',  'governance', 'Pemetaan login manajer -> outlet (dasar Row-Level Security)', '1 baris = 1 manajer x outlet', 'Internal', 'sql/dw/04_governance.sql', 'saat ada mutasi', NULL)
ON CONFLICT (schema_name, object_name) DO UPDATE SET object_type = EXCLUDED.object_type,
    domain_code = EXCLUDED.domain_code, layer = EXCLUDED.layer, description = EXCLUDED.description,
    grain = EXCLUDED.grain, classification = EXCLUDED.classification, source_lineage = EXCLUDED.source_lineage,
    refresh_frequency = EXCLUDED.refresh_frequency, retention_policy = EXCLUDED.retention_policy;

-- Deskripsi katalog juga ditulis sebagai COMMENT PostgreSQL (terlihat di psql \d+ dan BI tool)
DO $$
DECLARE c RECORD;
BEGIN
    FOR c IN SELECT * FROM gov.data_catalog LOOP
        CONTINUE WHEN to_regclass(format('%I.%I', c.schema_name, c.object_name)) IS NULL;
        EXECUTE format('COMMENT ON %s %I.%I IS %L',
                       CASE c.object_type WHEN 'view' THEN 'VIEW'
                                          WHEN 'materialized view' THEN 'MATERIALIZED VIEW' ELSE 'TABLE' END,
                       c.schema_name, c.object_name,
                       c.description || ' [' || c.classification || ']');
    END LOOP;
END $$;

-- ---------------------------------------------------------------- 5. KLASIFIKASI KOLOM
INSERT INTO gov.column_classification AS k VALUES
 ('secure', 'customer_pii', 'full_name',  'PII',     'skema secure; masking gov.mask_name; baca via gov.read_customer_pii'),
 ('secure', 'customer_pii', 'phone_e164', 'PII',     'skema secure; masking gov.mask_phone; dipseudonimkan jadi customer_hash'),
 ('secure', 'customer_pii', 'email',      'PII',     'skema secure; masking gov.mask_email'),
 ('secure', 'customer_pii', 'birth_date', 'PII',     'skema secure; di DW hanya disimpan sebagai age_band'),
 ('dw', 'dim_customer', 'customer_hash',  'Rahasia', 'SHA-256 + salt dari nomor HP (pseudonim, tidak bisa dibalik tanpa salt)'),
 ('dw', 'dim_customer', 'age_band',       'Internal','generalisasi tanggal lahir'),
 ('dw', 'review_text',  'text_raw',       'Rahasia', 'bisa memuat info pribadi tulisan pelanggan; retensi RP04'),
 ('dw', 'review_text',  'text_clean',     'Rahasia', 'retensi RP04'),
 ('gov', 'quarantine_log', 'payload',     'Rahasia', 'baris mentah yang ditolak; retensi RP07')
ON CONFLICT (schema_name, table_name, column_name) DO UPDATE SET
    classification = EXCLUDED.classification, protection = EXCLUDED.protection;

COMMENT ON COLUMN dw.fact_transaction.gross_amount      IS 'Nilai transaksi sebelum diskon & komisi (Rp)';
COMMENT ON COLUMN dw.fact_transaction.net_amount        IS 'gross_amount - discount_amount - commission_amount (Rp)';
COMMENT ON COLUMN dw.fact_transaction.commission_amount IS 'Komisi platform delivery (20% untuk GoFood/GrabFood)';
COMMENT ON COLUMN dw.fact_transaction.wait_minutes      IS 'Waktu tunggu pesanan (menit); hanya tersedia di POS modern; SLA 8 menit';
COMMENT ON COLUMN dw.fact_transaction.load_path         IS 'batch = jalur Airflow/ETL harian, realtime = jalur LISTEN/NOTIFY';
COMMENT ON COLUMN dw.fact_review.sentiment_score        IS 'Skor sentimen leksikon -1..1 (pipeline/nlp.py)';
COMMENT ON COLUMN dw.fact_review.asp_kecepatan          IS 'Aspek kecepatan: -1 dikeluhkan, 0 tidak disebut, 1 dipuji';
COMMENT ON COLUMN dw.dim_product.valid_to               IS 'SCD Type 2: akhir masa berlaku versi; 9999-12-31 = versi aktif';

-- Katalog tingkat kolom: dibangun otomatis dari kamus sistem PostgreSQL
CREATE OR REPLACE VIEW gov.v_column_catalog AS
SELECT n.nspname AS schema_name, c.relname AS object_name, a.attnum AS ordinal,
       a.attname AS column_name, format_type(a.atttypid, a.atttypmod) AS data_type,
       col_description(c.oid, a.attnum) AS description,
       coalesce(k.classification, dc.classification, 'Internal') AS classification,
       k.protection, dc.domain_code
  FROM pg_attribute a
  JOIN pg_class c     ON c.oid = a.attrelid
  JOIN pg_namespace n ON n.oid = c.relnamespace
  LEFT JOIN gov.data_catalog dc ON dc.schema_name = n.nspname AND dc.object_name = c.relname
  LEFT JOIN gov.column_classification k
         ON k.schema_name = n.nspname AND k.table_name = c.relname AND k.column_name = a.attname
 WHERE a.attnum > 0 AND NOT a.attisdropped
   AND c.relkind IN ('r', 'v', 'm')
   AND n.nspname IN ('ref', 'dw', 'mart', 'rt', 'gov', 'secure')
   AND c.relname NOT LIKE 'mv\_%';
GRANT SELECT ON gov.v_column_catalog TO kn_base;

-- ---------------------------------------------------------------- 6. KEBIJAKAN AKSES TERTULIS
INSERT INTO gov.access_policy AS p VALUES
 ('kn_executive',      'Direktur', 'Memantau kinerja seluruh outlet & ekspansi',
  'seluruh dw, semua mart, monitor realtime', 'semua outlet', 'termasking (v_customer_masked)', 'Head of Data'),
 ('kn_outlet_manager', 'Manajer outlet (login mgr_<outlet>)', 'Mengelola target outletnya',
  'fakta penjualan & ulasan, semua mart, KPI hari ini', 'hanya outletnya (Row-Level Security)', 'tidak ada', 'Manajer Operasional'),
 ('kn_marketing',      'Manajer Marketing & CX', 'Kepuasan pelanggan & promo',
  'ulasan + teks, sentimen, pelanggan termasking, mart customer_voice/menu_engineering/daily_outlet_kpi', 'semua outlet', 'termasking', 'Manajer Marketing & CX'),
 ('kn_finance',        'Manajer Keuangan', 'Pendapatan per kanal & komisi platform',
  'fakta penjualan, dimensi pendukung, mart revenue_by_channel/daily_outlet_kpi/menu_engineering', 'semua outlet', 'tidak ada', 'Manajer Keuangan'),
 ('kn_data_steward',   'Data Analyst (BI)', 'Menjaga definisi, kualitas, master data',
  'baca semua skema kecuali PII mentah; ubah antrean MDM, aturan DQ, katalog, alias', 'semua outlet',
  'hanya via gov.read_customer_pii (wajib alasan, tercatat); boleh menjalankan forget_customer & apply_retention', 'Head of Data'),
 ('kn_etl',            'Akun layanan pipeline', 'Memuat & memperbarui data',
  'tulis staging/ref/dw/rt, log gov, PII (insert/update)', 'semua baris', 'tulis saja (tidak untuk analisis)', 'Head of Data'),
 ('kn_auditor',        'Auditor internal', 'Memeriksa kepatuhan & jejak perubahan',
  'audit_log, retention_log, erasure_register, pemetaan akses, kebijakan, katalog', 'tidak membaca data bisnis', 'tidak ada', 'Direktur'),
 ('kn_dashboard',      'Aplikasi dashboard', 'Login aplikasi; berganti persona dengan SET ROLE',
  'tidak ada hak sendiri (NOINHERIT)', 'mengikuti persona aktif', 'mengikuti persona aktif', 'Head of Data')
ON CONFLICT (role_name) DO UPDATE SET persona = EXCLUDED.persona, purpose = EXCLUDED.purpose,
    allowed_data = EXCLUDED.allowed_data, row_scope = EXCLUDED.row_scope, pii_access = EXCLUDED.pii_access,
    approved_by = EXCLUDED.approved_by
WHERE (p.persona, p.purpose, p.allowed_data, p.row_scope, p.pii_access, p.approved_by)
      IS DISTINCT FROM (EXCLUDED.persona, EXCLUDED.purpose, EXCLUDED.allowed_data, EXCLUDED.row_scope,
                        EXCLUDED.pii_access, EXCLUDED.approved_by);

-- Hak NYATA di database (untuk dibandingkan auditor dengan kebijakan tertulis di atas)
CREATE OR REPLACE VIEW gov.v_effective_grants AS
SELECT r.rolname AS role_name, n.nspname AS schema_name, c.relname AS object_name,
       CASE c.relkind WHEN 'r' THEN 'table' WHEN 'v' THEN 'view' WHEN 'm' THEN 'materialized view' END AS object_type,
       string_agg(DISTINCT a.privilege_type, ', ' ORDER BY a.privilege_type) AS privileges,
       c.relrowsecurity AS row_level_security
  FROM pg_class c
  JOIN pg_namespace n ON n.oid = c.relnamespace
  CROSS JOIN LATERAL aclexplode(c.relacl) a
  JOIN pg_roles r ON r.oid = a.grantee
 WHERE n.nspname IN ('staging', 'ref', 'dw', 'mart', 'rt', 'gov', 'secure')
   AND r.rolname LIKE 'kn\_%'
 GROUP BY r.rolname, n.nspname, c.relname, c.relkind, c.relrowsecurity;
GRANT SELECT ON gov.v_effective_grants TO kn_auditor, kn_data_steward;

-- ---------------------------------------------------------------- 7. KESEGARAN DATA (beranda dashboard)
CREATE OR REPLACE VIEW gov.v_data_freshness AS
SELECT 'Batch ETL sukses terakhir' AS item, max(finished_at) AS last_update,
       'run #' || max(run_id)::text AS detail
  FROM gov.etl_run WHERE status = 'SUCCESS'
UNION ALL
SELECT 'Refresh data mart terakhir', max(finished_at), NULL
  FROM gov.etl_step_log WHERE step = 'refresh_marts'
UNION ALL
SELECT 'Event realtime terakhir', max(loaded_at), count(*)::text || ' event tercatat'
  FROM rt.event_log
UNION ALL
SELECT 'Transaksi terakhir ' || source_system, max(trx_ts), count(*)::text || ' transaksi'
  FROM dw.fact_transaction GROUP BY source_system
UNION ALL
SELECT 'Cuaca (S5) sampai', max(full_date)::timestamptz, NULL FROM dw.dim_weather_hour
UNION ALL
SELECT 'Ulasan (S4) terakhir', max(d.full_date)::timestamptz, count(*)::text || ' ulasan'
  FROM dw.fact_review r JOIN dw.dim_date d USING (date_key);
GRANT SELECT ON gov.v_data_freshness TO kn_base;
