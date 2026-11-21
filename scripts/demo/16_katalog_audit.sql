-- Screenshot 16 | Metadata & akuntabilitas: domain/owner, katalog, kebijakan vs hak nyata, audit trail
-- Jalankan: docker compose exec -T dw-db psql -U kn_dashboard -d kopinusa_dw < scripts/demo/16_katalog_audit.sql
\pset pager off
\pset footer off
SET ROLE kn_auditor;
\echo '=== Domain data: Owner, Steward, Custodian ==='
SELECT domain_code, domain_name, data_owner, data_steward, data_custodian FROM gov.data_domain ORDER BY 1;
\echo '=== Katalog metadata (lapisan core DW & secure) ==='
SELECT schema_name || '.' || object_name AS objek, domain_code AS domain, classification AS klasifikasi,
       grain, retention_policy AS retensi
  FROM gov.data_catalog WHERE layer IN ('core DW', 'secure') ORDER BY classification DESC, 1 LIMIT 12;
\echo '=== Kolom berklasifikasi PII / Rahasia (katalog tingkat kolom) ==='
SELECT schema_name || '.' || object_name || '.' || column_name AS kolom, classification, protection
  FROM gov.v_column_catalog WHERE classification IN ('PII', 'Rahasia') AND protection IS NOT NULL ORDER BY 2, 1;
\echo '=== Kebijakan tertulis vs hak NYATA di database ==='
SELECT p.role_name, p.row_scope, p.pii_access, count(g.object_name) AS objek_yang_bisa_diakses
  FROM gov.access_policy p LEFT JOIN gov.v_effective_grants g USING (role_name)
 GROUP BY p.role_name, p.row_scope, p.pii_access ORDER BY 1;
\echo '=== Audit trail terbaru ==='
SELECT audit_id, changed_at::timestamp(0) AS waktu, db_user AS persona, table_name, operation,
       left(coalesce(row_key::text, ''), 40) AS kunci, left(changes::text, 60) AS perubahan
  FROM gov.audit_log ORDER BY audit_id DESC LIMIT 8;
RESET ROLE;
