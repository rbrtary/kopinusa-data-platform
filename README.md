# KopiNusa Integrated Data Platform

Enterprise Data System end-to-end untuk jaringan kedai kopi multi-outlet (perusahaan fiktif).
Final Project mata kuliah **Enterprise Data System** — Robert Aryawan Hartono (24.K3.0012).

> Status: **Tahap 1 — desain** (prototipe dibangun pada Tahap 2). Panduan menjalankan
> lengkap akan tersedia di `docs/INSTALL.md`.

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

## Menjalankan (tahap sumber data)

```bash
docker compose up -d --build        # pos-db, mongo, dw-db + seed (data sumber) + etl (pipeline batch)
docker compose logs -f seed         # tunggu sampai muncul "Sumber data siap."
docker compose logs -f etl          # tunggu sampai muncul "Selesai: run #... SUCCESS"
```

Seed membangkitkan data S1–S4 secara deterministik (`SEED=2026`) lalu mengisi
PostgreSQL POS dan MongoDB. Ringkasan jumlah baris dan "penyakit data" yang ditanam:
`data/sources/_generation_report.json`.

## Dokumentasi

| Dokumen | Isi |
|---|---|
| [`docs/BLUEPRINT.md`](docs/BLUEPRINT.md) | desain lengkap: masalah bisnis, arsitektur, star schema, aturan DQ, governance |
| [`docs/SETUP_LAPTOP.md`](docs/SETUP_LAPTOP.md) | menyiapkan Docker, Git, dan mengambil data cuaca riil |

## Atribusi data

- Data cuaca: [Open-Meteo.com](https://open-meteo.com/) — lisensi CC BY 4.0.
- Kalender libur: SKB 3 Menteri tentang Hari Libur Nasional dan Cuti Bersama Tahun 2026.
- Data operasional KopiNusa (transaksi, ulasan, pelanggan) adalah **data simulasi** yang
  dibangkitkan generator ber-seed; nama perusahaan dan outlet fiktif.
