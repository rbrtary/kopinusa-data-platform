# KopiNusa Integrated Data Platform

Enterprise Data System end-to-end untuk jaringan kedai kopi multi-outlet (perusahaan fiktif).
Final Project mata kuliah **Enterprise Data System** — Robert Aryawan Hartono (24.K3.0012).

> Status: **lengkap**. Seluruh komponen berjalan dan lulus uji: sumber data S1–S5, ETL batch + DQ +
> MDM + NLP, Data Warehouse, jalur realtime, tata kelola (governance) + data mart, dashboard 9 halaman,
> orkestrasi Airflow, serta uji replikasi dari clone bersih. Panduan instalasi & verifikasi
> replikasi: [`docs/INSTALL.md`](docs/INSTALL.md). Dataset siap periksa: [`dataset/`](dataset/).

## Ringkasnya

- **5 sumber data hybrid**: POS PostgreSQL (realtime), Excel outlet lama, JSON GoFood/GrabFood,
  ulasan pelanggan di MongoDB (teks), API cuaca Open-Meteo + kalender libur (riil).
- **2 jalur integrasi**: batch harian (Python + Apache Airflow) dan realtime
  (trigger PostgreSQL + LISTEN/NOTIFY + outbox).
- **Repository**: Data Lake (bronze/silver) + Data Warehouse PostgreSQL (star schema, data marts).
- **Kualitas data**: 6 dimensi, 20 aturan, diukur sebelum & sesudah pembersihan; MDM produk,
  outlet, dan pelanggan.
- **Tata kelola**: owner/steward/custodian, role + Row-Level Security, masking PII, retensi,
  katalog metadata, lineage, audit trail.
- **Dashboard**: Streamlit — deskriptif, diagnostik, prediktif (regresi), preskriptif.

## Menjalankan

```bash
docker compose up -d --build        # pos-db, mongo, dw-db + seed + etl + rt-processor + pos-simulator + dashboard
docker compose logs -f seed         # tunggu sampai muncul "Sumber data siap."
docker compose logs -f etl          # tunggu sampai muncul "Selesai: run #... SUCCESS"
docker compose run --rm --no-deps etl python -m pipeline.checks replikasi   # harus: HASIL: LULUS
```

Seed membangkitkan data S1–S4 secara deterministik (`SEED=2026`) lalu mengisi
PostgreSQL POS dan MongoDB. Ringkasan jumlah baris dan "penyakit data" yang ditanam:
`data/sources/_generation_report.json`.

### Dataset

Seluruh data sumber yang dipakai (S1–S5, 41 berkas, ± 63 MB setelah diekstrak) tersedia sebagai
[`dataset/dataset_kopinusa_seed2026.zip`](dataset/dataset_kopinusa_seed2026.zip) (10,5 MB) beserta
keterangan isi dan checksum di [`dataset/README.md`](dataset/README.md). Paket ini hanya untuk
diperiksa tanpa Docker; menjalankan platform tidak memerlukannya karena `seed` membangkitkan ulang
data yang identik.

### Uji jalur realtime

```bash
docker compose logs -f rt-processor                              # event masuk tiap 2-6 detik
docker compose exec rt-processor python -m realtime.report       # latensi & integritas

# uji beban: 300 transaksi secepatnya (boleh paralel dengan pos-simulator)
docker compose run --rm --no-deps pos-simulator python -m realtime.pos_simulator --burst 300

# uji ketahanan: processor mati, kasir tetap bertransaksi, lalu catch-up dari outbox
docker compose stop rt-processor
docker compose run --rm --no-deps pos-simulator python -m realtime.pos_simulator --burst 20
docker compose up -d --no-deps rt-processor
docker compose logs rt-processor | grep -E "catch-up|aktif"          # "catch-up outbox: N event"
```

### Tata kelola & data mart

Setiap skrip memperlihatkan satu aspek governance (hasilnya dipakai sebagai bukti di laporan):

```bash
docker compose exec -T dw-db psql -U kn_dashboard -d kopinusa_dw < scripts/demo/11_rls_manajer.sql
docker compose exec -T dw-db psql -U kn_dashboard -d kopinusa_dw < scripts/demo/12_hak_akses_persona.sql
docker compose exec -T dw-db psql -U kn_dashboard -d kopinusa_dw < scripts/demo/13_privasi_pii.sql
docker compose exec -T dw-db psql -U postgres     -d kopinusa_dw < scripts/demo/14_hak_dihapus_uu_pdp.sql
docker compose exec -T dw-db psql -U kn_dashboard -d kopinusa_dw < scripts/demo/15_retensi.sql
docker compose exec -T dw-db psql -U kn_dashboard -d kopinusa_dw < scripts/demo/16_katalog_audit.sql
docker compose exec -T dw-db psql -U kn_dashboard -d kopinusa_dw < scripts/demo/17_data_mart.sql
docker compose run --rm --no-deps etl python -m pipeline.retention --as-of 2029-12-01   # retensi (dry-run)
```

### Dashboard

```bash
docker compose up -d --no-deps dashboard     # lalu buka http://localhost:8501
```

Pilih **persona** di sidebar (Direktur, Manajer Gerai, Marketing & CX, Keuangan, Data Steward,
Auditor). Aplikasi login sebagai `kn_dashboard` (tanpa hak sendiri) lalu berganti persona dengan
`SET ROLE`, sehingga hak akses, Row-Level Security, dan masking ditegakkan oleh PostgreSQL. Bagian
yang tidak boleh dilihat persona tersebut tampil sebagai peringatan 🔒 dari database.

| Halaman | Pertanyaan bisnis | Level analitik |
|---|---|---|
| Ringkasan Eksekutif | BQ2 gerai & kanal yang tumbuh | deskriptif |
| Monitoring Realtime | BQ1 penjualan hari ini, saat ini | deskriptif (live, segar tiap 3 detik) |
| Operasional & Jam Sibuk | BQ3 jam sibuk & SLA 8 menit | diagnostik |
| Menu Engineering | BQ4 menu andalan & beban | diagnostik |
| Suara Pelanggan | BQ6 keluhan × waktu tunggu POS (hybrid) | diagnostik |
| Cuaca, Prediksi & Rekomendasi | BQ5 efek cuaca · BQ7 prediksi 7 hari | prediktif & preskriptif |
| Kualitas Data | BQ8 skor DQ sebelum/sesudah | tata kelola |
| Tata Kelola Data | katalog, lineage, simulasi akses, privasi, retensi, audit | tata kelola |

Setelah mengubah kode atau `requirements.txt`: `docker compose build` lalu
`docker compose up -d --no-deps dashboard`.

### Orkestrasi Airflow (opsional)

Airflow memakai *profile* tersendiri sehingga tidak ikut menyala pada `docker compose up` biasa.

```bash
docker compose --profile airflow build airflow       # sekali saja (± 5-10 menit)
docker compose --profile airflow up -d airflow       # lalu buka http://localhost:8080
docker compose logs -f airflow                       # tunggu sampai muncul api-server & scheduler berjalan
```

Login dengan user `admin` dan password `AIRFLOW_ADMIN_PASSWORD` (bawaan `kopinusa_airflow`).
DAG `kopinusa_daily_batch` (5 task: cek sumber → ETL → verifikasi DQ → kesegaran mart → retensi)
awalnya dalam keadaan *paused*: aktifkan dengan toggle, atau jalankan sekali dengan tombol *Trigger*.
Waktu di UI bawaan UTC; klik ikon jam `+00:00` di kiri bawah dan pilih `Asia/Jakarta`.

Setiap pemeriksaan juga bisa dijalankan manual tanpa Airflow:

```bash
docker compose run --rm --no-deps etl python -m pipeline.checks sources
docker compose run --rm --no-deps etl python -m pipeline.checks dq
docker compose run --rm --no-deps etl python -m pipeline.checks freshness
```

## Dokumentasi

| Dokumen | Isi |
|---|---|
| [`docs/INSTALL.md`](docs/INSTALL.md) | instalasi dari nol, verifikasi replikasi satu perintah, Airflow, mematikan & membersihkan, pemecahan masalah |
| [`docs/BLUEPRINT.md`](docs/BLUEPRINT.md) | desain lengkap: masalah bisnis, arsitektur, star schema, aturan DQ, governance |
| [`docs/SETUP_LAPTOP.md`](docs/SETUP_LAPTOP.md) | menyiapkan Docker, Git, dan mengambil data cuaca riil |

## Atribusi data

- Data cuaca: [Open-Meteo.com](https://open-meteo.com/) — lisensi CC BY 4.0.
- Kalender libur: SKB 3 Menteri tentang Hari Libur Nasional dan Cuti Bersama Tahun 2026.
- Data operasional KopiNusa (transaksi, ulasan, pelanggan) adalah **data simulasi** yang
  dibangkitkan generator ber-seed; nama perusahaan dan outlet fiktif.
