-- ============================================================================
-- Data Warehouse KopiNusa | database: kopinusa_dw
-- Tahap ini baru membuat skema-skemanya; tabel diisi bertahap (lihat BLUEPRINT §9).
-- ============================================================================
CREATE SCHEMA IF NOT EXISTS staging;  -- tabel silver yang dimuat (fungsi ODS)
CREATE SCHEMA IF NOT EXISTS ref;      -- master & referensi
CREATE SCHEMA IF NOT EXISTS dw;       -- star schema (fact constellation)
CREATE SCHEMA IF NOT EXISTS mart;     -- materialized view per departemen
CREATE SCHEMA IF NOT EXISTS rt;       -- KPI live, event log, alert
CREATE SCHEMA IF NOT EXISTS gov;      -- katalog, lineage, DQ, kebijakan, audit
CREATE SCHEMA IF NOT EXISTS secure;   -- PII pelanggan (akses sangat terbatas)
REVOKE ALL ON SCHEMA staging, ref, dw, mart, rt, gov, secure FROM PUBLIC;
