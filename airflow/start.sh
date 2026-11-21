#!/bin/sh
# Menyalakan Airflow KopiNusa di dalam container:
#   1. membuat database metadata "airflow" di dw-db bila belum ada
#   2. menulis password user admin (dari variabel AIRFLOW_ADMIN_PASSWORD, bukan dari Git)
#   3. menjalankan Airflow mode standalone (scheduler + dag-processor + triggerer + api-server/UI)
set -e

# Container berjalan dengan UID host (mis. 1000) yang tidak terdaftar di image, padahal Airflow
# menolak berjalan tanpa nama user. Daftarkan UID ini sebagai user "airflow" (cara yang sama
# dipakai image resmi Airflow; /etc/passwd dibuat bisa ditulisi grup 0 di Dockerfile).
if ! whoami >/dev/null 2>&1; then
    echo "airflow:x:$(id -u):0:Airflow KopiNusa:${AIRFLOW_HOME:-/opt/airflow}:/bin/sh" >> /etc/passwd
fi

python - <<'PY'
import json, os, time
import psycopg2

dsn = os.environ["AIRFLOW_DB_ADMIN_DSN"]          # koneksi ke database "postgres" di dw-db
for attempt in range(30):
    try:
        conn = psycopg2.connect(dsn)
        break
    except psycopg2.OperationalError:
        time.sleep(2)
else:
    raise SystemExit("dw-db tidak bisa dihubungi")
conn.autocommit = True
cur = conn.cursor()
cur.execute("SELECT 1 FROM pg_database WHERE datname = 'airflow'")
if cur.fetchone() is None:
    cur.execute("CREATE DATABASE airflow")
    print("Database metadata 'airflow' dibuat di dw-db")
conn.close()

path = os.environ["AIRFLOW__CORE__SIMPLE_AUTH_MANAGER_PASSWORDS_FILE"]
with open(path, "w") as f:
    json.dump({"admin": os.environ.get("AIRFLOW_ADMIN_PASSWORD", "kopinusa_airflow")}, f)
PY

exec airflow standalone
