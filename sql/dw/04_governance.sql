-- ============================================================================
-- F. DATA GOVERNANCE — People · Policy · Technology (BLUEPRINT §12)
--   1. Role database (least privilege)            §12.2
--   2. Pemetaan manajer -> outlet + fungsi cakupan  §12.2 (dasar Row-Level Security)
--   3. Domain, katalog metadata, klasifikasi       §12.1, §12.5
--   4. Privasi: masking, akses PII tercatat, hak dihapus (UU PDP)  §12.3
--   5. Audit trail (trigger)                       §12.5
--   6. Kebijakan & eksekusi retensi                §12.4
-- Seluruh berkas idempoten: aman dijalankan ulang setiap kali pipeline berjalan.
-- Hak akses (GRANT) dan isi katalog diatur di 06_access_catalog.sql, setelah
-- semua objek (termasuk data mart di 05) sudah ada.
-- ============================================================================

SET client_min_messages = warning;   -- sembunyikan NOTICE "sudah ada" saat dijalankan ulang

-- Siapa pelakunya: persona aktif (hasil SET ROLE). Di dalam fungsi SECURITY DEFINER
-- current_user berubah menjadi pemilik fungsi, tetapi setelan 'role' tetap persona asli.
CREATE OR REPLACE FUNCTION gov.actor() RETURNS TEXT
LANGUAGE sql STABLE AS $$
    SELECT coalesce(nullif(current_setting('role', true), 'none'), session_user::text)
$$;

-- ---------------------------------------------------------------- 1. ROLE
-- Role tanpa login = "jabatan". Role dengan login = orang/aplikasi.
DO $$
DECLARE r text;
BEGIN
    FOREACH r IN ARRAY ARRAY['kn_base', 'kn_executive', 'kn_outlet_manager', 'kn_marketing',
                             'kn_finance', 'kn_data_steward', 'kn_etl', 'kn_auditor'] LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
            EXECUTE format('CREATE ROLE %I NOLOGIN', r);
        END IF;
    END LOOP;
    -- Akun aplikasi dashboard. NOINHERIT: tidak mewarisi hak apa pun secara otomatis;
    -- hanya bisa "berganti persona" lewat SET ROLE. Password diatur oleh pipeline
    -- (pipeline/common.py: migrate) dari variabel DASHBOARD_DB_PASSWORD.
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'kn_dashboard') THEN
        CREATE ROLE kn_dashboard LOGIN NOINHERIT;
    END IF;
END $$;

-- kn_base = hak dasar yang dimiliki semua persona (lihat skor DQ, katalog, lineage)
GRANT kn_base TO kn_executive, kn_outlet_manager, kn_marketing, kn_finance,
                 kn_data_steward, kn_auditor;
GRANT kn_executive, kn_outlet_manager, kn_marketing, kn_finance,
      kn_data_steward, kn_auditor TO kn_dashboard;

-- ---------------------------------------------------------------- 2. CAKUPAN OUTLET
CREATE TABLE IF NOT EXISTS gov.user_outlet_access (
    role_name   NAME        NOT NULL,              -- login manajer, mis. mgr_smg02
    outlet_code VARCHAR(10) NOT NULL,
    granted_by  TEXT        NOT NULL DEFAULT 'Manajer Operasional (Data Owner)',
    granted_at  TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (role_name, outlet_code)
);
INSERT INTO gov.user_outlet_access (role_name, outlet_code) VALUES
    ('mgr_smg01', 'SMG01'), ('mgr_smg02', 'SMG02'), ('mgr_smg03', 'SMG03'),
    ('mgr_slo01', 'SLO01'), ('mgr_slo02', 'SLO02'), ('mgr_ygy01', 'YGY01')
ON CONFLICT DO NOTHING;

-- Login per manajer outlet. Tanpa password: hanya bisa masuk dari dalam server
-- (docker compose exec dw-db psql -U mgr_smg02 ...) atau lewat dashboard (SET ROLE).
DO $$
DECLARE r name;
BEGIN
    FOR r IN SELECT DISTINCT role_name FROM gov.user_outlet_access LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
            EXECUTE format('CREATE ROLE %I LOGIN', r);
        END IF;
        EXECUTE format('GRANT kn_outlet_manager TO %I', r);
        EXECUTE format('GRANT %I TO kn_dashboard', r);
    END LOOP;
END $$;

-- Daftar outlet yang boleh dilihat seorang pengguna.
-- Manajer outlet -> hanya outlet yang dipetakan; persona lain -> semua outlet (+ 'ALL').
-- SECURITY DEFINER: fungsi boleh membaca tabel pemetaan, pemanggil tidak perlu.
CREATE OR REPLACE FUNCTION gov.is_outlet_scoped(p_user NAME) RETURNS BOOLEAN
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
    SELECT NOT coalesce((SELECT rolsuper FROM pg_roles WHERE rolname = p_user), false)
       AND pg_has_role(p_user, 'kn_outlet_manager', 'MEMBER')
$$;

CREATE OR REPLACE FUNCTION gov.visible_outlets(p_user NAME) RETURNS TEXT[]
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
    SELECT CASE WHEN gov.is_outlet_scoped(p_user)
        THEN coalesce((SELECT array_agg(outlet_code::text) FROM gov.user_outlet_access
                        WHERE role_name = p_user), '{}')
        ELSE coalesce((SELECT array_agg(outlet_code::text) FROM dw.dim_outlet), '{}') || '{ALL}'::text[]
    END
$$;

CREATE OR REPLACE FUNCTION gov.visible_outlet_keys(p_user NAME) RETURNS INT[]
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
    SELECT coalesce(array_agg(outlet_key), '{}') FROM dw.dim_outlet
     WHERE outlet_code = ANY (gov.visible_outlets(p_user))
$$;

-- Row-Level Security: aturan baris dipasang di TABEL, bukan di aplikasi -> berlaku
-- untuk semua cara akses (dashboard, psql, BI tool). Pemilik tabel (postgres,
-- dipakai pipeline) tidak terkena RLS. (SELECT ...) membuat fungsi dievaluasi sekali.
DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['dw.fact_transaction', 'dw.fact_sales_line', 'dw.fact_review', 'dw.dim_outlet'] LOOP
        EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS p_outlet_scope ON %s', t);
        EXECUTE format('CREATE POLICY p_outlet_scope ON %s FOR SELECT USING '
                       '(outlet_key = ANY ((SELECT gov.visible_outlet_keys(current_user))::int[]))', t);
        EXECUTE format('DROP POLICY IF EXISTS p_etl_write ON %s', t);
        EXECUTE format('CREATE POLICY p_etl_write ON %s TO kn_etl USING (true) WITH CHECK (true)', t);
    END LOOP;
END $$;

-- Teks ulasan tidak punya outlet_key: ikut aturan baris fact_review lewat subquery
ALTER TABLE dw.review_text ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS p_outlet_scope ON dw.review_text;
CREATE POLICY p_outlet_scope ON dw.review_text FOR SELECT
    USING (review_id IN (SELECT review_id FROM dw.fact_review));
DROP POLICY IF EXISTS p_etl_write ON dw.review_text;
CREATE POLICY p_etl_write ON dw.review_text TO kn_etl USING (true) WITH CHECK (true);

ALTER TABLE rt.alert ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS p_outlet_scope ON rt.alert;
CREATE POLICY p_outlet_scope ON rt.alert FOR SELECT
    USING (outlet_code IS NULL OR outlet_code = ANY ((SELECT gov.visible_outlets(current_user))::text[]));
DROP POLICY IF EXISTS p_etl_write ON rt.alert;
CREATE POLICY p_etl_write ON rt.alert TO kn_etl USING (true) WITH CHECK (true);

-- KPI live dihitung dengan hak PEMANGGIL -> otomatis ikut RLS (manajer hanya melihat outletnya)
ALTER VIEW rt.v_kpi_today SET (security_invoker = true);

-- ---------------------------------------------------------------- 3. METADATA
CREATE TABLE IF NOT EXISTS gov.schema_version (
    component  TEXT PRIMARY KEY,
    version    TEXT NOT NULL,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE IF NOT EXISTS gov.data_domain (
    domain_code    VARCHAR(12) PRIMARY KEY,
    domain_name    TEXT NOT NULL,
    data_owner     TEXT NOT NULL,       -- bertanggung jawab atas keputusan & akses
    data_steward   TEXT NOT NULL,       -- menjaga definisi & kualitas
    data_custodian TEXT NOT NULL,       -- menjalankan sistem secara teknis
    description    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS gov.data_catalog (
    schema_name       NAME NOT NULL,
    object_name       NAME NOT NULL,
    object_type       TEXT NOT NULL,     -- table / view / materialized view
    domain_code       VARCHAR(12) REFERENCES gov.data_domain,
    layer             TEXT NOT NULL,     -- staging / reference / core DW / mart / speed layer / governance / secure
    description       TEXT NOT NULL,
    grain             TEXT,
    classification    TEXT NOT NULL CHECK (classification IN ('Publik', 'Internal', 'Rahasia', 'PII')),
    source_lineage    TEXT,              -- dari mana datanya
    refresh_frequency TEXT,
    retention_policy  VARCHAR(5),        -- rujukan gov.retention_policy
    PRIMARY KEY (schema_name, object_name)
);

-- Klasifikasi per kolom (yang lebih ketat dari klasifikasi tabelnya)
CREATE TABLE IF NOT EXISTS gov.column_classification (
    schema_name    NAME NOT NULL,
    table_name     NAME NOT NULL,
    column_name    NAME NOT NULL,
    classification TEXT NOT NULL CHECK (classification IN ('Publik', 'Internal', 'Rahasia', 'PII')),
    protection     TEXT NOT NULL,       -- bagaimana kolom ini dilindungi
    PRIMARY KEY (schema_name, table_name, column_name)
);

-- Kebijakan akses tertulis (POLICY). Hak teknisnya (TECHNOLOGY) ada di 06 dan
-- bisa dibandingkan lewat gov.v_effective_grants.
CREATE TABLE IF NOT EXISTS gov.access_policy (
    role_name     NAME PRIMARY KEY,
    persona       TEXT NOT NULL,
    purpose       TEXT NOT NULL,
    allowed_data  TEXT NOT NULL,
    row_scope     TEXT NOT NULL,
    pii_access    TEXT NOT NULL,
    approved_by   TEXT NOT NULL
);

-- ---------------------------------------------------------------- 4. PRIVASI
ALTER TABLE secure.customer_pii ADD COLUMN IF NOT EXISTS erased_at TIMESTAMPTZ;
ALTER TABLE dw.dim_customer     ADD COLUMN IF NOT EXISTS is_erased BOOLEAN NOT NULL DEFAULT false;

-- Daftar subjek data yang sudah dihapus. Hanya menyimpan hash (pseudonim) agar
-- pipeline tidak memuat ulang PII-nya dari sistem sumber (suppression list).
CREATE TABLE IF NOT EXISTS gov.erasure_register (
    customer_hash CHAR(64) PRIMARY KEY,
    requested_at  TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    reason        TEXT NOT NULL,
    handled_by    TEXT NOT NULL DEFAULT gov.actor()
);

-- Fungsi masking: tampilan cukup untuk dikenali pemilik data, tidak cukup untuk disalahgunakan
CREATE OR REPLACE FUNCTION gov.mask_name(p TEXT) RETURNS TEXT
LANGUAGE sql IMMUTABLE AS $$
    SELECT string_agg(left(w, 1) || '***', ' ' ORDER BY i)
      FROM unnest(string_to_array(nullif(btrim(p), ''), ' ')) WITH ORDINALITY AS u(w, i)
     WHERE w <> ''
$$;

CREATE OR REPLACE FUNCTION gov.mask_phone(p TEXT) RETURNS TEXT          -- +6281234567890 -> 0812****7890
LANGUAGE sql IMMUTABLE AS $$
    SELECT CASE WHEN p IS NULL THEN NULL
                ELSE '0' || substr(p, 4, 3) || '****' || right(p, 4) END
$$;

CREATE OR REPLACE FUNCTION gov.mask_email(p TEXT) RETURNS TEXT          -- budi@gmail.com -> b***@gmail.com
LANGUAGE sql IMMUTABLE AS $$
    SELECT CASE WHEN p IS NULL OR position('@' IN p) = 0 THEN NULL
                ELSE left(p, 1) || '***' || substr(p, position('@' IN p)) END
$$;

-- Normalisasi nomor HP ke E.164 — logika SAMA dengan pipeline/mdm.py normalize_phone
CREATE OR REPLACE FUNCTION gov.normalize_phone(p TEXT) RETURNS TEXT
LANGUAGE plpgsql IMMUTABLE AS $$
DECLARE d TEXT := regexp_replace(coalesce(p, ''), '\D', '', 'g');
BEGIN
    IF d = '' THEN RETURN NULL; END IF;
    IF d LIKE '62%' THEN d := substr(d, 3);
    ELSIF d LIKE '0%' THEN d := substr(d, 2);
    END IF;
    d := '+62' || d;
    RETURN CASE WHEN d ~ '^\+628\d{8,11}$' THEN d END;
END $$;

-- Penegakan di level database: data pelanggan yang sudah dihapus tidak bisa
-- terisi lagi, siapa pun penulisnya (pipeline batch, impor manual, dll.)
CREATE OR REPLACE FUNCTION gov.fn_enforce_erasure() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM gov.erasure_register e WHERE e.customer_hash = NEW.customer_hash) THEN
        IF TG_TABLE_NAME = 'customer_pii' THEN
            NEW.full_name := NULL; NEW.phone_e164 := NULL; NEW.email := NULL; NEW.birth_date := NULL;
            NEW.erased_at := coalesce(NEW.erased_at, clock_timestamp());
        ELSE
            NEW.gender := NULL; NEW.age_band := NULL; NEW.is_erased := true;
        END IF;
    END IF;
    RETURN NEW;
END $$;
CREATE OR REPLACE TRIGGER trg_enforce_erasure BEFORE INSERT OR UPDATE ON secure.customer_pii
    FOR EACH ROW EXECUTE FUNCTION gov.fn_enforce_erasure();
CREATE OR REPLACE TRIGGER trg_enforce_erasure BEFORE INSERT OR UPDATE ON dw.dim_customer
    FOR EACH ROW EXECUTE FUNCTION gov.fn_enforce_erasure();

-- ---------------------------------------------------------------- 5. AUDIT TRAIL
CREATE TABLE IF NOT EXISTS gov.audit_log (
    audit_id     BIGSERIAL PRIMARY KEY,
    changed_at   TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    db_user      TEXT NOT NULL DEFAULT gov.actor(),      -- persona aktif (setelah SET ROLE)
    login_user   TEXT NOT NULL DEFAULT session_user,     -- akun yang login
    application  TEXT DEFAULT current_setting('application_name', true),
    table_name   TEXT NOT NULL,
    operation    TEXT NOT NULL,                          -- INSERT / UPDATE / DELETE / READ_PII / ERASE / RETENTION
    row_key      JSONB,
    changes      JSONB                                   -- {kolom: {old, new}} atau daftar kolom saja (PII)
);
CREATE INDEX IF NOT EXISTS ix_audit_time ON gov.audit_log (changed_at);
ALTER TABLE gov.audit_log ALTER COLUMN db_user SET DEFAULT gov.actor();
ALTER TABLE gov.erasure_register ALTER COLUMN handled_by SET DEFAULT gov.actor();

-- TG_ARGV[0] = kolom kunci (dipisah koma), TG_ARGV[1] = 'mask' -> nilai tidak dicatat (PII)
CREATE OR REPLACE FUNCTION gov.fn_audit() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE
    o JSONB := CASE WHEN TG_OP <> 'INSERT' THEN to_jsonb(OLD) END;
    n JSONB := CASE WHEN TG_OP <> 'DELETE' THEN to_jsonb(NEW) END;
    keys TEXT[] := string_to_array(TG_ARGV[0], ',');
    masked BOOLEAN := coalesce(TG_ARGV[1], '') = 'mask';
    diff JSONB := '{}';
    k TEXT;
BEGIN
    FOR k IN SELECT jsonb_object_keys(coalesce(n, o)) LOOP
        CONTINUE WHEN k IN ('updated_at', 'loaded_at');
        IF (o -> k) IS DISTINCT FROM (n -> k) THEN
            diff := diff || jsonb_build_object(k, CASE WHEN masked THEN '"***"'::jsonb
                                                       ELSE jsonb_build_object('old', o -> k, 'new', n -> k) END);
        END IF;
    END LOOP;
    IF TG_OP = 'UPDATE' AND diff = '{}' THEN       -- upsert tanpa perubahan nilai -> tidak dicatat
        RETURN NEW;
    END IF;
    INSERT INTO gov.audit_log (table_name, operation, row_key, changes)
    VALUES (TG_TABLE_SCHEMA || '.' || TG_TABLE_NAME, TG_OP,
            (SELECT jsonb_object_agg(x, coalesce(n, o) -> x) FROM unnest(keys) AS x),
            CASE WHEN TG_OP = 'UPDATE' THEN diff
                 WHEN masked THEN to_jsonb(ARRAY(SELECT jsonb_object_keys(coalesce(n, o))))
                 ELSE coalesce(n, o) END);
    RETURN coalesce(NEW, OLD);
END $$;

-- Pemuatan awal PII (ribuan baris) dicatat SATU baris ringkasan, bukan per pelanggan
CREATE OR REPLACE FUNCTION gov.fn_audit_bulk_insert() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE c BIGINT;
BEGIN
    SELECT count(*) INTO c FROM new_rows;
    IF c > 0 THEN
        INSERT INTO gov.audit_log (table_name, operation, row_key, changes)
        VALUES (TG_TABLE_SCHEMA || '.' || TG_TABLE_NAME, 'INSERT', NULL,
                jsonb_build_object('rows', c, 'note', 'pemuatan massal oleh pipeline; nilai PII tidak dicatat'));
    END IF;
    RETURN NULL;
END $$;

DO $$
DECLARE r RECORD;
BEGIN
    FOR r IN SELECT * FROM (VALUES
            ('ref.product_master',      'product_code',            '',     'IUD'),
            ('ref.product_price',       'product_code,valid_from', '',     'IUD'),
            ('ref.outlet_master',       'outlet_code',             '',     'IUD'),
            ('ref.product_alias',       'alias_norm',              '',     'IUD'),
            ('ref.outlet_alias',        'alias_norm',              '',     'IUD'),
            ('dw.dim_product',          'product_code,valid_from', '',     'IUD'),
            ('gov.mdm_review_queue',    'entity,alias_norm',       '',     'IUD'),
            ('gov.user_outlet_access',  'role_name,outlet_code',   '',     'IUD'),
            ('gov.access_policy',       'role_name',               '',     'IUD'),
            ('gov.retention_policy',    'policy_id',               '',     'IUD'),
            ('secure.customer_pii',     'customer_hash',           'mask', 'UD')
        ) AS v(tbl, keycols, opt, ops)
    LOOP
        CONTINUE WHEN to_regclass(r.tbl) IS NULL;   -- retention_policy dibuat di bawah
        EXECUTE format('CREATE OR REPLACE TRIGGER trg_audit AFTER %s ON %s FOR EACH ROW '
                       'EXECUTE FUNCTION gov.fn_audit(%L, %L)',
                       CASE r.ops WHEN 'IUD' THEN 'INSERT OR UPDATE OR DELETE' ELSE 'UPDATE OR DELETE' END,
                       r.tbl, r.keycols, r.opt);
    END LOOP;
END $$;
CREATE OR REPLACE TRIGGER trg_audit_bulk AFTER INSERT ON secure.customer_pii
    REFERENCING NEW TABLE AS new_rows FOR EACH STATEMENT EXECUTE FUNCTION gov.fn_audit_bulk_insert();

-- Akses PII asli: hanya lewat fungsi ini, wajib menyebut alasan, dan selalu tercatat
CREATE OR REPLACE FUNCTION gov.read_customer_pii(p_customer_hash TEXT, p_reason TEXT)
RETURNS TABLE (customer_hash CHAR(64), full_name TEXT, phone_e164 TEXT, email TEXT, birth_date DATE)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
BEGIN
    IF coalesce(length(btrim(p_reason)), 0) < 10 THEN
        RAISE EXCEPTION 'Alasan akses PII wajib diisi (minimal 10 karakter)';
    END IF;
    INSERT INTO gov.audit_log (table_name, operation, row_key, changes)
    VALUES ('secure.customer_pii', 'READ_PII', jsonb_build_object('customer_hash', p_customer_hash),
            jsonb_build_object('reason', p_reason));
    RETURN QUERY SELECT p.customer_hash, p.full_name, p.phone_e164, p.email, p.birth_date
                   FROM secure.customer_pii p WHERE p.customer_hash = p_customer_hash;
END $$;

-- Hak penghapusan data pribadi (UU No. 27 Tahun 2022 tentang Pelindungan Data Pribadi).
-- PII dianonimkan; angka penjualan tetap utuh karena fakta hanya memegang customer_key.
CREATE OR REPLACE FUNCTION gov.forget_customer(p_phone TEXT,
                                               p_reason TEXT DEFAULT 'Permintaan penghapusan oleh subjek data (UU PDP)')
RETURNS TABLE (customer_hash CHAR(64), transactions_kept BIGINT, status TEXT)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE
    v_phone TEXT := gov.normalize_phone(p_phone);
    v_hash  CHAR(64);
BEGIN
    IF v_phone IS NULL THEN
        RAISE EXCEPTION 'Nomor HP tidak valid: %', p_phone;
    END IF;
    SELECT c.customer_hash INTO v_hash FROM secure.customer_pii c WHERE c.phone_e164 = v_phone;
    IF v_hash IS NULL THEN
        RETURN QUERY SELECT NULL::CHAR(64), 0::BIGINT, 'TIDAK DITEMUKAN (atau sudah dihapus sebelumnya)';
        RETURN;
    END IF;
    INSERT INTO gov.erasure_register (customer_hash, reason) VALUES (v_hash, p_reason)
    ON CONFLICT DO NOTHING;
    UPDATE secure.customer_pii c SET full_name = NULL WHERE c.customer_hash = v_hash;   -- trigger menghapus semua PII
    UPDATE dw.dim_customer d SET is_erased = true WHERE d.customer_hash = v_hash;       -- trigger menghapus atribut demografi
    INSERT INTO gov.audit_log (table_name, operation, row_key, changes)
    VALUES ('secure.customer_pii', 'ERASE', jsonb_build_object('customer_hash', v_hash),
            jsonb_build_object('reason', p_reason));
    RETURN QUERY
        SELECT v_hash, (SELECT count(*) FROM dw.fact_transaction f
                         JOIN dw.dim_customer d USING (customer_key) WHERE d.customer_hash = v_hash),
               'DIHAPUS: PII dianonimkan, transaksi tetap tercatat tanpa identitas'::TEXT;
END $$;

-- Tampilan pelanggan untuk Marketing & Direktur: PII termasking
CREATE OR REPLACE VIEW dw.v_customer_masked WITH (security_barrier) AS
SELECT d.customer_key,
       d.customer_hash,
       gov.mask_name(p.full_name)   AS full_name_masked,
       gov.mask_phone(p.phone_e164) AS phone_masked,
       gov.mask_email(p.email)      AS email_masked,
       d.age_band, d.gender, d.member_since, d.home_outlet, d.source_count, d.is_erased
FROM dw.dim_customer d
LEFT JOIN secure.customer_pii p USING (customer_hash);

-- ---------------------------------------------------------------- 6. RETENSI
CREATE TABLE IF NOT EXISTS gov.retention_policy (
    policy_id        VARCHAR(5) PRIMARY KEY,
    data_object      TEXT NOT NULL,
    retention_period INTERVAL NOT NULL,
    period_label     TEXT NOT NULL,
    date_basis       TEXT NOT NULL,        -- kolom/tanggal acuan umur data
    action           TEXT NOT NULL CHECK (action IN ('DELETE', 'ANONYMIZE', 'NULLIFY_TEXT', 'ARCHIVE')),
    executor         TEXT NOT NULL,        -- siapa yang mengeksekusi
    legal_basis      TEXT NOT NULL,
    is_active        BOOLEAN NOT NULL DEFAULT true
);
CREATE OR REPLACE TRIGGER trg_audit AFTER INSERT OR UPDATE OR DELETE ON gov.retention_policy
    FOR EACH ROW EXECUTE FUNCTION gov.fn_audit('policy_id', '');

INSERT INTO gov.retention_policy AS r VALUES
 ('RP01', 'dw.fact_transaction, dw.fact_sales_line', '10 years', '10 tahun', 'trx_ts / date_key', 'ARCHIVE',
  'manual oleh Data Custodian setelah persetujuan Data Owner',
  'Kewajiban menyimpan dokumen pembukuan (UU KUP) - pasal dikutip di laporan'),
 ('RP02', 'datalake/bronze (berkas mentah)', '2 years', '2 tahun', 'partisi ingest_date', 'DELETE',
  'pipeline/retention.py', 'Kebutuhan audit & pemrosesan ulang; minimisasi data'),
 ('RP03', 'secure.customer_pii', '2 years', 'aktif + 2 tahun tidak aktif',
  'transaksi terakhir / tanggal daftar member', 'ANONYMIZE', 'gov.apply_retention()',
  'Prinsip pembatasan penyimpanan, UU No. 27 Tahun 2022 (PDP)'),
 ('RP04', 'dw.review_text', '3 years', '3 tahun', 'tanggal ulasan', 'NULLIFY_TEXT', 'gov.apply_retention()',
  'Minimisasi data: teks dihapus, skor sentimen & aspek tetap disimpan'),
 ('RP05', 'rt.event_log', '90 days', '90 hari', 'received_at', 'DELETE', 'gov.apply_retention()',
  'Kebutuhan operasional monitoring realtime'),
 ('RP06', 'gov.audit_log', '5 years', '5 tahun', 'changed_at', 'ARCHIVE',
  'manual oleh Data Custodian setelah persetujuan Auditor', 'Akuntabilitas & audit internal'),
 ('RP07', 'gov.quarantine_log', '1 year', '1 tahun', 'logged_at', 'DELETE', 'gov.apply_retention()',
  'Payload karantina bisa memuat data mentah; disimpan secukupnya untuk perbaikan')
ON CONFLICT (policy_id) DO UPDATE SET
    data_object = EXCLUDED.data_object, retention_period = EXCLUDED.retention_period,
    period_label = EXCLUDED.period_label, date_basis = EXCLUDED.date_basis, action = EXCLUDED.action,
    executor = EXCLUDED.executor, legal_basis = EXCLUDED.legal_basis
WHERE (r.data_object, r.retention_period, r.period_label, r.date_basis, r.action, r.executor, r.legal_basis)
      IS DISTINCT FROM (EXCLUDED.data_object, EXCLUDED.retention_period, EXCLUDED.period_label,
                        EXCLUDED.date_basis, EXCLUDED.action, EXCLUDED.executor, EXCLUDED.legal_basis);

CREATE TABLE IF NOT EXISTS gov.retention_log (
    run_at        TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    as_of         DATE NOT NULL,
    dry_run       BOOLEAN NOT NULL,
    policy_id     VARCHAR(5) NOT NULL,
    cutoff        DATE NOT NULL,
    affected_rows BIGINT,
    executed_by   TEXT NOT NULL DEFAULT gov.actor()
);
ALTER TABLE gov.retention_log ALTER COLUMN executed_by SET DEFAULT gov.actor();

-- Mengeksekusi kebijakan retensi.
--   dry_run = true  -> hanya menghitung baris yang AKAN terkena (aman, default)
--   p_as_of         -> "seandainya hari ini tanggal X" (hanya untuk dry-run), dipakai
--                      untuk mendemonstrasikan efek kebijakan pada data 2026.
CREATE OR REPLACE FUNCTION gov.apply_retention(p_dry_run BOOLEAN DEFAULT true,
                                               p_as_of DATE DEFAULT current_date)
RETURNS TABLE (policy_id VARCHAR(5), data_object TEXT, action TEXT, cutoff DATE,
               affected_rows BIGINT, note TEXT)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE
    p   RECORD;
    v_cut DATE;
    v_n BIGINT;
    v_note TEXT;
BEGIN
    IF NOT p_dry_run AND p_as_of <> current_date THEN
        RAISE EXCEPTION 'Tanggal simulasi hanya boleh dipakai dengan dry_run = true';
    END IF;
    FOR p IN SELECT * FROM gov.retention_policy r WHERE r.is_active ORDER BY r.policy_id LOOP
        v_cut := (p_as_of - p.retention_period)::date;
        v_n := NULL; v_note := NULL;
        CASE p.policy_id
        WHEN 'RP01' THEN
            SELECT count(*) INTO v_n FROM dw.fact_transaction f WHERE f.trx_ts < v_cut;
            v_note := 'hanya dihitung; pengarsipan dilakukan manual';
        WHEN 'RP02' THEN
            v_note := 'berkas di data lake dieksekusi oleh pipeline/retention.py';
        WHEN 'RP03' THEN
            WITH last_act AS (
                SELECT d.customer_hash,
                       greatest(d.member_since, max(f.trx_ts)::date) AS last_active
                  FROM dw.dim_customer d
                  LEFT JOIN dw.fact_transaction f USING (customer_key)
                 WHERE NOT d.is_erased
                 GROUP BY d.customer_hash, d.member_since)
            SELECT count(*) INTO v_n FROM last_act WHERE coalesce(last_active, DATE '1900-01-01') < v_cut;
            IF NOT p_dry_run AND v_n > 0 THEN
                INSERT INTO gov.erasure_register (customer_hash, reason)
                SELECT l.customer_hash, 'Retensi RP03: tidak aktif > 2 tahun'
                  FROM (SELECT d.customer_hash, greatest(d.member_since, max(f.trx_ts)::date) AS last_active
                          FROM dw.dim_customer d LEFT JOIN dw.fact_transaction f USING (customer_key)
                         WHERE NOT d.is_erased GROUP BY d.customer_hash, d.member_since) l
                 WHERE coalesce(l.last_active, DATE '1900-01-01') < v_cut
                ON CONFLICT DO NOTHING;
                UPDATE secure.customer_pii c SET full_name = NULL
                 WHERE c.customer_hash IN (SELECT e.customer_hash FROM gov.erasure_register e) AND c.erased_at IS NULL;
                UPDATE dw.dim_customer d SET is_erased = true
                 WHERE d.customer_hash IN (SELECT e.customer_hash FROM gov.erasure_register e) AND NOT d.is_erased;
            END IF;
        WHEN 'RP04' THEN
            SELECT count(*) INTO v_n FROM dw.review_text t JOIN dw.fact_review r USING (review_id)
             WHERE r.date_key < to_char(v_cut, 'YYYYMMDD')::int AND (t.text_raw IS NOT NULL OR t.text_clean IS NOT NULL);
            IF NOT p_dry_run AND v_n > 0 THEN
                UPDATE dw.review_text t SET text_raw = NULL, text_clean = NULL FROM dw.fact_review r
                 WHERE r.review_id = t.review_id AND r.date_key < to_char(v_cut, 'YYYYMMDD')::int
                   AND (t.text_raw IS NOT NULL OR t.text_clean IS NOT NULL);
            END IF;
        WHEN 'RP05' THEN
            SELECT count(*) INTO v_n FROM rt.event_log e WHERE e.received_at < v_cut;
            IF NOT p_dry_run AND v_n > 0 THEN
                DELETE FROM rt.event_log e WHERE e.received_at < v_cut;
            END IF;
        WHEN 'RP06' THEN
            SELECT count(*) INTO v_n FROM gov.audit_log a WHERE a.changed_at < v_cut;
            v_note := 'hanya dihitung; pengarsipan dilakukan manual';
        WHEN 'RP07' THEN
            SELECT count(*) INTO v_n FROM gov.quarantine_log q WHERE q.logged_at < v_cut;
            IF NOT p_dry_run AND v_n > 0 THEN
                DELETE FROM gov.quarantine_log q WHERE q.logged_at < v_cut;
            END IF;
        ELSE
            v_note := 'kebijakan belum punya eksekutor';
        END CASE;

        INSERT INTO gov.retention_log (as_of, dry_run, policy_id, cutoff, affected_rows)
        VALUES (p_as_of, p_dry_run, p.policy_id, v_cut, v_n);
        IF NOT p_dry_run AND coalesce(v_n, 0) > 0 AND p.action <> 'ARCHIVE' THEN
            INSERT INTO gov.audit_log (table_name, operation, row_key, changes)
            VALUES (p.data_object, 'RETENTION', jsonb_build_object('policy_id', p.policy_id),
                    jsonb_build_object('cutoff', v_cut, 'rows', v_n, 'action', p.action));
        END IF;
        policy_id := p.policy_id; data_object := p.data_object; action := p.action;
        cutoff := v_cut; affected_rows := v_n; note := v_note;
        RETURN NEXT;
    END LOOP;
END $$;
