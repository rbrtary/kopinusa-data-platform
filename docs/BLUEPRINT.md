# BLUEPRINT — KopiNusa Integrated Data Platform

**Final Project Enterprise Data System (EDS)** · Robert Aryawan Hartono (24.K3.0012)
Versi 1.0 · 18 November 2026 · Status: desain disetujui untuk dibangun (Tahap 1)

> Dokumen ini adalah **sumber kebenaran desain**. Kode, Proposal, Dokumen Desain Sistem,
> Laporan Akhir, dan video semuanya mengikuti nama, angka, dan keputusan di sini.
> Jika ada perubahan saat implementasi, blueprint ini diperbarui lebih dulu
> (itulah cara menjaga "benang merah" antartahap).

---

## 0. Cara membaca

| Kalau kamu ingin tahu… | Baca bagian |
|---|---|
| Ceritanya dalam 1 menit | §1 |
| Masalah bisnis & siapa yang berkepentingan | §2–§5 |
| Komponen wajib brief A–F | §6 (A), §8 (B), §9 (C), §10 (D), §11 (E), §12 (F) |
| Gambaran arsitektur & alasan pilihan teknologi | §7 |
| Bukti semua butir brief terpenuhi | §16 |
| Apa yang harus kamu kuasai sebelum lanjut | §19 |

---

## 1. Ringkasan proyek

**KopiNusa** (PT KopiNusa Sejahtera, *perusahaan fiktif*) adalah jaringan kedai kopi dengan
6 outlet di Semarang, Surakarta, dan Yogyakarta. Data penjualannya tersebar di lima tempat:
POS modern, file Excel dari outlet lama, ekspor JSON dari GoFood/GrabFood, ulasan pelanggan,
dan data cuaca yang tak pernah dipakai. Laporan baru jadi **H+3** lewat rekap manual,
kualitas datanya buruk, dan keputusan diambil berdasarkan feeling.

Proyek ini membangun **Enterprise Data System** end-to-end yang:
1. **mengintegrasikan 5 sumber data hybrid** (terstruktur, semi-terstruktur, tidak terstruktur);
2. memprosesnya lewat **dua jalur**: batch harian (Python + Airflow) dan **realtime**
   (trigger PostgreSQL + LISTEN/NOTIFY);
3. menyimpannya di **Data Lake** (bronze/silver) dan **Data Warehouse** (star schema);
4. **mengukur kualitas data** pada 6 dimensi sebelum & sesudah pembersihan;
5. menerapkan **tata kelola** (owner/steward, role & RLS, masking PII, retensi, metadata, audit);
6. menyajikan **dashboard** yang menjawab 8 pertanyaan bisnis, dari deskriptif sampai preskriptif.

---

## 2. Konteks bisnis

### 2.1 Profil perusahaan (fiktif)

- Berdiri 2019 di Semarang; ekspansi ke Surakarta (2022) dan Yogyakarta (2023).
- Dua outlet hasil akuisisi (2023) masih memakai aplikasi kasir lama yang hanya bisa ekspor Excel.
- 30 menu (SKU) — lihat Lampiran A. Kanal penjualan: dine-in, takeaway, GoFood, GrabFood.
- Kantor pusat: Direktur, Operasional, Marketing & CX, Keuangan, Purchasing, tim Data/IT.

### 2.2 Outlet (master data `ref.outlet_master`)

| Kode | Nama outlet | Kota | Karakter area | Sistem kasir | Jam buka |
|---|---|---|---|---|---|
| SMG01 | KopiNusa Pandanaran | Semarang | Perkantoran / CBD | POS modern (S1) | 07.00–22.00 |
| SMG02 | KopiNusa Tembalang | Semarang | Kampus | POS modern (S1) | 08.00–23.00 |
| SMG03 | KopiNusa Banyumanik | Semarang | Perumahan | POS modern (S1) | 08.00–22.00 |
| SLO01 | KopiNusa Slamet Riyadi | Surakarta | Pusat kota | POS modern (S1) | 07.00–22.00 |
| SLO02 | KopiNusa Manahan | Surakarta | Perumahan & olahraga | Kasir lama → Excel (S2) | 08.00–22.00 |
| YGY01 | KopiNusa Prawirotaman | Yogyakarta | Wisata | Kasir lama → Excel (S2) | 09.00–23.00 |

Nama outlet fiktif; nama jalan/area dipakai hanya sebagai penanda lokasi umum.

### 2.3 Masalah bisnis (dipetakan ke tantangan di brief)

| Tantangan menurut brief | Wujudnya di KopiNusa |
|---|---|
| Data tersebar (*data silo*) | 5 sistem terpisah; tidak ada yang memegang angka gabungan |
| Format beragam | tabel SQL, `.xlsx` dengan header berbeda per outlet, JSON bersarang dengan skema berbeda per platform, teks bebas, JSON API |
| Kualitas data rendah | "Kopsu Aren" vs "Es Kopi Susu Gula Aren", transaksi dobel karena *retry*, waktu UTC vs WIB, nomor HP beragam format, rating di luar 1–5 |
| Integrasi antardepartemen kurang | Operasional, Marketing, dan Keuangan memakai angka pendapatan yang berbeda (Keuangan memasukkan ojol, Operasional tidak) |
| Analisis terbatas | rekap Excel manual H+3; tak ada analisis jam sibuk, cuaca, keluhan, apalagi prediksi |

**Dampak:** keputusan stok, jadwal barista, promo, dan perbaikan layanan terlambat dan tidak
berbasis data. Besarnya dampak (mis. pendapatan yang hilang saat antrean panjang) akan
**dihitung dari data** di Laporan Akhir, bukan diasumsikan.

---

## 3. Tujuan & ukuran keberhasilan

| ID | Tujuan | Ukuran keberhasilan (diuji di Tahap 3) |
|---|---|---|
| T1 | Satu sumber kebenaran | 5/5 sumber masuk ke Data Warehouse dengan definisi KPI yang sama |
| T2 | Informasi lebih cepat | POS modern: transaksi tampil di dashboard < 5 detik; sumber lain: H+1 (batch 02.00 WIB) — dari sebelumnya H+3 |
| T3 | Kualitas data terukur | skor 6 dimensi DQ tercatat tiap run; atribut kritis ≥ 98% setelah pembersihan; 100% baris yang ditolak tercatat alasannya |
| T4 | Insight untuk keputusan | dashboard menjawab BQ1–BQ8 (§4) dan menghasilkan rekomendasi |
| T5 | Tata kelola | setiap dataset punya owner/steward; akses berbasis peran + RLS per outlet; PII termasking; kebijakan retensi bisa dieksekusi; audit trail aktif |
| T6 | Dapat direplikasi | `docker compose up` di mesin bersih → angka verifikasi identik (checksum) dan bebas error |

---

## 4. Pertanyaan bisnis (Business Questions)

Setiap halaman dashboard menjawab minimal satu pertanyaan berikut.

| ID | Pertanyaan | Penanya | Level analitik |
|---|---|---|---|
| BQ1 | Berapa penjualan hari ini per outlet, **saat ini**? | Direktur, Manajer Outlet | Deskriptif (realtime) |
| BQ2 | Outlet & kanal mana yang tumbuh atau turun? | Direktur, Keuangan | Deskriptif |
| BQ3 | Kapan jam sibuk tiap outlet, dan apakah waktu tunggu melewati SLA 8 menit? | Operasional | Diagnostik |
| BQ4 | Menu mana yang "bintang" dan mana yang membebani? | Operasional, Marketing | Diagnostik |
| BQ5 | Bagaimana cuaca & hari libur memengaruhi penjualan (minuman dingin, delivery saat hujan)? | Direktur, Purchasing | Diagnostik |
| BQ6 | Apa keluhan utama pelanggan per outlet, dan apakah terkait data operasional? | Marketing & CX | Diagnostik (hybrid) |
| BQ7 | Berapa prediksi penjualan 7 hari ke depan? | Direktur, Purchasing | Prediktif |
| BQ8 | Seberapa bisa dipercaya datanya? | Semua, Data Steward | Kualitas data |

Rekomendasi (level **preskriptif**) diturunkan dari BQ3–BQ7, contoh: "tambah barista di
outlet X jam 16–19", "aktifkan promo delivery saat prakiraan hujan".

---

## 5. Business Architecture

### 5.1 Stakeholder

| Stakeholder | Kepentingan | Yang dipakai | Peran tata kelola |
|---|---|---|---|
| Direktur | kinerja seluruh outlet, ekspansi | ringkasan eksekutif, prediksi | Data user (eksekutif) |
| Manajer Operasional | SLA layanan, jadwal staf, menu | jam sibuk, waktu tunggu, live monitor | **Data Owner** domain Penjualan & Produk |
| Manajer Outlet (×6) | target outletnya | data outletnya saja | Data user (dibatasi RLS) |
| Manajer Marketing & CX | kepuasan pelanggan, promo | ulasan, sentimen, member | **Data Owner** domain Pelanggan & Ulasan |
| Manajer Keuangan | pendapatan semua kanal, komisi ojol | pendapatan per kanal | **Data Owner** domain Kanal & Keuangan |
| Purchasing | kebutuhan bahan baku | prediksi permintaan per menu | Data user |
| Data Analyst (BI) | definisi & kualitas data | skor DQ, katalog, antrean MDM | **Data Steward** |
| Data Engineer / IT | menjalankan platform | seluruh sistem (teknis) | **Data Custodian** |
| Auditor internal | kepatuhan & jejak perubahan | audit log, kebijakan | Auditor (baca saja) |

### 5.2 Proses bisnis: sekarang (as-is) vs sesudah (to-be)

**As-is — laporan H+3, manual:**
1. Kasir mencatat transaksi (POS modern di 4 outlet, aplikasi lama di 2 outlet).
2. Malam hari, manajer outlet lama mengekspor Excel dan mengirimnya lewat WhatsApp/email.
3. Admin pusat mengunduh rekap ojol dari portal merchant seminggu sekali.
4. Admin menggabungkan semuanya di Excel: copy-paste, menyamakan nama menu secara manual.
5. Direktur menerima PDF mingguan. Ulasan dibaca sesekali oleh Marketing.

**To-be — realtime + H+1, otomatis:**
1. Setiap transaksi di POS modern langsung menjadi *event* dan tampil di dashboard dalam hitungan detik.
2. Pukul 02.00 WIB, pipeline batch (Airflow) menarik Excel, JSON ojol, ulasan MongoDB, dan cuaca;
   memvalidasi kualitas; lalu memuat ke Data Warehouse.
3. Pagi hari dashboard sudah terbarui; skor kualitas data terlihat; baris bermasalah masuk antrean steward.
4. Setiap peran membuka dashboard sesuai hak aksesnya (self-service).

---

## 6. A. Data Sources — 5 sumber, 5 teknologi

| ID | Sistem sumber | Teknologi & format | Jenis data | Pemilik | Cara ekstraksi | Frekuensi | Volume target (Mei–Okt 2026) |
|---|---|---|---|---|---|---|---|
| S1 | POS modern (4 outlet) | PostgreSQL `kopinusa_pos` | Terstruktur | Operasional | SQL inkremental (watermark) + **realtime** trigger NOTIFY | realtime & harian | ± 160 rb transaksi |
| S2 | Kasir lama (SLO02, YGY01) | file `.xlsx` bulanan | Terstruktur, kotor | Operasional | baca file baru di folder landing | bulanan/harian | ± 63 rb transaksi (112 rb baris item) |
| S3 | Portal merchant GoFood & GrabFood | file `.json` bulanan, skema berbeda per platform | Semi-terstruktur | Keuangan | parsing JSON bersarang | bulanan | ± 39 rb pesanan |
| S4 | Agregator ulasan (Google Maps, GoFood, GrabFood) | MongoDB `kopinusa_cx.reviews` | **Tidak terstruktur** (teks bebas) | Marketing & CX | query MongoDB inkremental | harian | ± 4.000 ulasan |
| S5 | Data eksternal | REST API Open-Meteo (JSON) + kalender libur SKB 3 Menteri (CSV) | Semi-terstruktur, **riil** | Tim Data | HTTP GET → snapshot | sekali + saat perlu | 3 kota × 184 hari × 24 jam |

**Kenapa ini hybrid?** S1–S2 terstruktur, S3 & S5 semi-terstruktur, S4 tidak terstruktur.
Integrasi terjadi ketika teks ulasan (S4) diubah menjadi kolom terstruktur (skor sentimen,
aspek keluhan) lalu digabung dengan transaksi (S1–S3) dan cuaca (S5) di Data Warehouse.

### 6.1 "Penyakit data" yang sengaja ditanam

Data internal disimulasikan dengan generator ber-seed (`SEED=2026`), jadi masalah kualitasnya
diketahui jumlahnya dan dapat diuji (pola yang sama dengan tugas governance UMKM sebelumnya:
"nilai yang diharapkan").

| Sumber | Masalah yang ditanam | Dimensi DQ yang menguji |
|---|---|---|
| S1 | transaksi dobel akibat *retry* jaringan (isi sama, ID beda), `payment_method` kosong, qty negatif, waktu di masa depan | Uniqueness, Completeness, Validity, Timeliness |
| S2 | header beda tiap outlet, tanggal teks campur format, harga teks "Rp 25.000", nama menu tidak baku, `Total ≠ Qty × Harga`, baris kosong & baris "TOTAL", baris dobel, nomor HP beragam format | Consistency, Validity, Accuracy, Uniqueness, Completeness |
| S3 | skema beda per platform, waktu GoFood dalam UTC, pesanan batal, pesanan dobel di batas bulan, `subtotal ≠ Σ item` | Consistency, Validity, Uniqueness, Accuracy |
| S4 | ulasan dobel (tersalin dua kali), teks kosong, rating 0/6 atau "5 bintang", nama outlet bervariasi, slang/typo/emoji | Uniqueness, Completeness, Validity, Consistency |
| S5 | (data riil) dicek kelengkapan jam & rentang suhu wajar | Completeness, Validity |

---

## 7. Arsitektur EDS

### 7.1 Pemetaan ke diagram "Arsitektur Data Enterprise System – Comprehensive View" (materi dosen)

| Lapisan di diagram dosen | Komponen KopiNusa | Teknologi |
|---|---|---|
| **Data Sources** | S1–S5 | PostgreSQL, Excel, JSON, MongoDB, REST API |
| **Integration & Ingestion** — ETL/ELT pipelines, batch processing | pipeline batch harian | Python (pandas) + Apache Airflow |
| — CDC / real-time streaming | trigger + *event outbox* + LISTEN/NOTIFY → stream processor | PostgreSQL + Python (psycopg) |
| — API gateway | ingest API cuaca | Python HTTP client |
| **Storage & Processing** — Data Lake/Lakehouse | Bronze (mentah, immutable) & Silver (bersih, Parquet) | filesystem + Parquet |
| — ODS | skema `staging` | PostgreSQL |
| — Enterprise Data Warehouse + Data Marts | star schema `dw` + materialized view `mart` | PostgreSQL |
| — Spark/Dask/Hadoop | pandas (cukup untuk volume ini); Spark = rencana skala | pandas |
| **Consumption & Analytics** — BI dashboard, self-service, DS/ML, reporting | dashboard Streamlit, prediksi regresi, laporan DQ | Streamlit, scikit-learn, Plotly |
| **Data Management & Governance** | DQ & MDM, role/RLS/masking, katalog & lineage, retensi & UU PDP, audit trail | skema `gov`, `secure`, `ref` |

### 7.2 Pola arsitektur: Lambda (batch + speed + serving)

- **Batch layer** — setiap malam memproses *semua* sumber secara lengkap dan menjadi angka resmi.
- **Speed layer** — memproses transaksi POS detik itu juga untuk monitoring live.
- **Serving layer** — Data Warehouse + mart yang dibaca dashboard.

Kedua jalur menulis ke tabel fakta yang sama dengan **kunci alami yang sama**
(`source_system, source_trx_id, line_no`) dan `ON CONFLICT`, sehingga transaksi tidak
terhitung dua kali; batch malam hari sekaligus mengoreksi (rekonsiliasi) hasil jalur cepat.

### 7.3 Kenapa teknologi ini? (Architecture Decision Record ringkas)

| Keputusan | Alternatif | Alasan |
|---|---|---|
| PostgreSQL untuk DW | Snowflake, BigQuery | gratis, dipakai di perkuliahan, mendukung star schema, materialized view, **RLS**, role, trigger, **NOTIFY**, JSONB — satu engine untuk banyak fitur governance; mudah direplikasi dosen tanpa akun cloud |
| MongoDB untuk ulasan (S4) | tabel PostgreSQL | dokumen ulasan dari banyak platform punya struktur berbeda; skema fleksibel (*schema-on-read*); sesuai prinsip *polyglot persistence* (materi Basis Data Enterprise) |
| Data Lake filesystem + Parquet | MinIO/S3 | sederhana & dapat direplikasi; Parquet kolumnar dan terkompresi; raw disimpan untuk audit dan pemrosesan ulang |
| Apache Airflow | cron, NiFi | DAG terlihat jelas, retry, jadwal, log per task; standar industri; disebut di brief |
| LISTEN/NOTIFY + outbox | Apache Kafka | volume puncak KopiNusa hanya ratusan transaksi per jam — jauh di bawah kemampuan PostgreSQL; Kafka baru sepadan untuk ribuan event per detik (rencana pengembangan). NOTIFY tidak tahan banting jika listener mati → ditutup dengan **tabel outbox** + rekonsiliasi batch |
| Streamlit | Power BI, Metabase | dashboard sebagai kode (tersimpan di Git, ter-replikasi), berjalan di Linux, interaktif; Power BI Desktop hanya Windows dan file `.pbix` sulit direplikasi |
| Docker Compose | instalasi manual | satu perintah untuk dosen; versi terkunci; hasil identik |

---

## 8. B. Data Integration

### 8.1 Jalur batch — DAG Airflow `kopinusa_daily_batch` (02.00 WIB)

**Tingkat orkestrasi (Airflow 3.3.2, `airflow/dags/kopinusa_daily_batch.py`).** DAG hanya mengatur
urutan, jadwal, retry, dan pencatatan; logikanya ada di modul `pipeline.*` sehingga tetap bisa
dijalankan manual tanpa Airflow.

```
cek_sumber ─► etl_batch ─► verifikasi_dq ─► cek_kesegaran_mart ─► laporan_retensi
 (retry 2×)    (retry 1×)   (tanpa retry: pemeriksaan deterministik)
```

| Task | Perintah | Lolos bila | Jika gagal |
|---|---|---|---|
| `cek_sumber` | `pipeline.checks sources` | DW, S1 POS, S4 MongoDB terjangkau; folder S2/S3 ada; snapshot S5 & referensi lengkap | ETL tidak dijalankan (task hilir `upstream_failed`), tidak ada data setengah jadi |
| `etl_batch` | `pipeline.batch` (inkremental) | run tercatat SUCCESS di `gov.etl_run` | run FAILED + alasan di `gov.etl_run.note` |
| `verifikasi_dq` | `pipeline.checks dq --trigger …` | run yang dipicu DAG ini SUCCESS & tidak ada aturan kritis di bawah ambang | data tidak dinyatakan siap pakai |
| `cek_kesegaran_mart` | `pipeline.checks freshness --trigger …` | 6 mart terisi & rekonsiliasi mart vs fakta (5 ukuran) selisih 0 | dashboard berisiko menampilkan angka salah |
| `laporan_retensi` | `pipeline.retention` | dry-run RP01–RP07 tercatat di `gov.retention_log` | — |

Keputusan desain:
- **Jadwal** `0 2 * * *` zona `Asia/Jakarta` (gerai tutup 23.00); `catchup=False` (hari yang terlewat
  tidak dijalankan ulang satu per satu, batch inkremental sudah mengambil semua data baru);
  `max_active_runs=1` (dua batch tidak boleh berjalan bersamaan).
- **Lineage Airflow → database.** Setiap task menerima `ETL_TRIGGER=airflow:<run_id>`; batch
  menyimpannya di `gov.etl_run.note` (mis. `pemicu: airflow:scheduled__2026-11-20T19:00:00+00:00`),
  dan task verifikasi menilai run batch yang *persis* dipicu DAG run tersebut.
- **Image `kopinusa-airflow`** dibangun dari `python:3.12-slim` (sama dengan image pipeline):
  Airflow dipasang dengan *constraints* resmi Apache, sedangkan dependensi pipeline di virtualenv
  terpisah agar versi pandas/numpy dsb. tidak bentrok.
- **Mode standalone + LocalExecutor** dalam satu container (± 1–1,5 GB RAM) karena prototipe
  berjalan di satu laptop; metadata Airflow di database `airflow` pada `dw-db`. Service diberi
  *profile* `airflow` sehingga tidak ikut menyala pada `docker compose up` biasa.
- **Keamanan:** login wajib (user `admin`, password dari `.env`); repo di-mount *read-only*, hanya
  `datalake/` yang bisa ditulis.

**Tingkat pipeline (di dalam task `etl_batch`):**

```
extract_pos ─┐
extract_excel ─┤
extract_delivery ─┼─► dq_profile_raw ─► transform_* + mdm_* + nlp_reviews ─► dq_profile_clean ─► [DQ gate]
extract_reviews ─┤                                                                                  │
extract_weather ─┘                                                                                  ▼
                                               load_dimensions ─► load_facts ─► refresh_marts ─► update_catalog_lineage
```

| Tahap | Isi | Keluaran |
|---|---|---|
| **Extract** | S1 inkremental berdasarkan watermark `updated_at` (mundur 10 menit / *lookback*; baris bertanggal masa depan tidak menggeser watermark); S2 file baru; S3 JSON; S4 dokumen baru; S5 snapshot | salinan mentah di `datalake/bronze/<sumber>/ingest_date=…/` |
| **DQ profile (raw)** | menjalankan aturan §10 pada data mentah | skor "sebelum" di `gov.dq_result` |
| **Transform** | standarisasi tipe/format/zona waktu, pemetaan skema per platform, MDM produk/outlet/pelanggan, pembersihan, deduplikasi | `datalake/silver/*.parquet` + tabel `staging` |
| **NLP ulasan** | normalisasi slang, sentimen leksikon, deteksi aspek | kolom terstruktur ulasan |
| **Karantina** | baris yang gagal aturan kritis tidak dibuang, tetapi disimpan beserta alasannya | `datalake/quarantine/…` + `gov.quarantine_log` |
| **DQ profile (clean) + gate** | skor "sesudah"; jika atribut kritis < ambang → DAG berhenti & alert | skor "sesudah" |
| **Load** | dimensi (SCD1; `dim_product` SCD2), fakta (upsert idempoten) | skema `dw` |
| **ELT marts** | agregasi di dalam PostgreSQL (SQL) | `REFRESH MATERIALIZED VIEW mart.*` |
| **Lineage** | jumlah baris masuk/keluar/ditolak per langkah | `gov.etl_run`, `gov.etl_step_log` |

**ETL + ELT:** pembersihan sumber heterogen dilakukan di Python (ETL), sedangkan agregasi mart
dilakukan di dalam warehouse dengan SQL (ELT). Brief mengizinkan keduanya; kita memakai yang
paling cocok untuk tiap langkah.

**Idempoten:** menjalankan ulang DAG untuk tanggal yang sama menghasilkan isi DW yang sama
(tiap baris punya `batch_id`; fakta memakai kunci alami + upsert). Ini syarat replikasi.

**Temuan pengujian Airflow (bahan Laporan Akhir).** Saat DAG pertama kali diuji dengan mode
inkremental, batch tidak mengambil satu pun transaksi POS baru. Penyebabnya: watermark S1
dihitung dari `max(updated_at)` *semua* baris yang diekstrak, termasuk data kotor bertanggal
masa depan (16-10-2027, yang memang ditanam untuk aturan V03), sehingga watermark melompat ke
2027 dan semua transaksi sesudahnya terlewat. Masalah ini tidak terlihat sebelumnya karena
service `etl` selalu berjalan dengan `--full`. Perbaikan: (1) watermark hanya dihitung dari baris
yang waktunya tidak di masa depan; (2) ekstraksi mundur 10 menit dari watermark untuk menangkap
transaksi yang di-commit sedikit terlambat (aman karena pemuatan memakai upsert); (3) watermark
yang terlanjur di masa depan otomatis dibatasi ke waktu batch terakhir. Setelah perbaikan, run
inkremental mengekstrak 57 transaksi baru (6 dikarantina, 1 dobel, 50 dimuat) dan watermark
kembali wajar. Pelajaran: data kotor tidak hanya merusak isi laporan, tetapi juga bisa merusak
*metadata* pipeline itu sendiri.

### 8.2 Jalur realtime — event-driven (pengembangan dari materi Realtime)

```
Kasir menyimpan transaksi (INSERT header + item, satu transaksi DB)
  └─► trigger AFTER INSERT:  INSERT pos.event_outbox  +  pg_notify('kopinusa_sales', payload JSON)
        └─► COMMIT → notifikasi terkirim
              └─► rt-processor (LISTEN): ambil item → validasi DQ realtime → petakan ke dimensi
                    → UPSERT dw.fact_sales_line & dw.fact_transaction (load_path='realtime')
                    → KPI hari ini (view rt.v_kpi_today), catat latensi di rt.event_log, tandai outbox processed
                          └─► dashboard "Monitoring Realtime" refresh tiap 3 detik
```

- **Outbox** = tabel event log seperti `transaction_events` di skrip dosen, ditambah kolom
  `processed_at`. Saat processor menyala ulang, ia memproses event yang belum ditandai →
  tidak ada event yang hilang walau NOTIFY tidak tahan banting.
- **pos-simulator** memasukkan transaksi baru tiap beberapa detik, hanya untuk outlet yang sedang
  buka (sesekali transaksi rusak untuk mendemonstrasikan validasi realtime).
- **Satu aturan, dua jalur.** rt-processor memakai aturan kritis yang sama dengan batch: V01
  (qty 1..50) dan V03 (dalam jam buka, tidak di masa depan). Batch adalah penentu akhir (prinsip
  Lambda): langkah `reconcile_speed_layer` menghapus baris `load_path='realtime'` yang tidak lolos
  ke hasil bersih batch (ditolak atau dobel) dan mencatatnya di `rt.batch_correction` (aturan &
  alasan), sedangkan baris realtime yang valid ditulis ulang menjadi `load_path='batch'`. Aturan
  U01 (dobel karena retry kasir dalam 60 detik) memang hanya bisa diperiksa batch, karena processor
  melihat satu event per waktu. Laporan integritas: event LOADED = transaksi live di DW + koreksi batch.
- **Temuan pengujian (21 Nov 2026).** Versi awal simulator tetap bertransaksi saat outlet tutup
  dan versi awal processor hanya memeriksa qty, sehingga ±6.800 transaksi malam masuk DW lewat
  jalur realtime padahal ditolak batch (V03 S1 raw turun ke 95,98%). Diperbaiki dengan tiga poin
  di atas; data uji yang terlanjur masuk dibersihkan sekali jalan dengan
  `scripts/maintenance/01_…_pos.sql` dan `02_…_dw.sql` (kriteria sama di kedua database).
- **Temuan pengujian (27 Nov 2026).** Uji beban `--burst` yang dijalankan bersamaan dengan service
  `pos-simulator` gagal dengan `UniqueViolation` pada `sales_transaction_pkey`. Penyebabnya: nomor
  urut transaksi diambil dari `count(*) + 1` di luar transaksi INSERT, sehingga dua simulator bisa
  mendapat nomor yang sama, dan setiap pengambilan memindai seluruh tabel (±66 ms). Perbaikan:
  nomor diambil di dalam transaksi INSERT dengan *advisory lock* per gerai-hari
  (`pg_advisory_xact_lock`) dan `max()` yang memakai indeks `idx_trx_outlet_time` (±0,9 ms).
  Uji ulang: 3 burst × 300 transaksi paralel menghasilkan 900 ID unik tanpa error, dan satu burst
  ±10× lebih cepat.
- Pengujian memakai indikator dari materi dosen: latensi (< 5 ms sangat baik … > 100 ms perlu
  diperiksa), integritas (jumlah transaksi = jumlah event), `pg_notification_queue_usage()`, beban.

---

## 9. C. Enterprise Data Repository

### 9.1 Data Lake (filesystem)

```
datalake/
├── bronze/      mentah, apa adanya, immutable     <sumber>/ingest_date=YYYY-MM-DD/...
├── silver/      bersih, terstandar, Parquet       <entitas>/part-*.parquet
└── quarantine/  baris ditolak + kolom alasan      <sumber>/<tanggal>.parquet
```

### 9.2 Database PostgreSQL `kopinusa_dw` — skema

| Skema | Isi | Siapa yang menulis |
|---|---|---|
| `staging` | tabel silver yang dimuat (fungsi ODS) | ETL |
| `ref` | master & referensi: outlet, produk, alias, kalender libur, leksikon sentimen, kata kunci aspek | ETL / Data Steward |
| `dw` | **star schema (fact constellation)** | ETL + rt-processor |
| `mart` | materialized view per departemen | ELT (refresh) |
| `rt` | KPI live, event log & latensi, alert | rt-processor |
| `gov` | katalog, lineage, aturan & hasil DQ, karantina, kebijakan akses & retensi, audit log | ETL / Steward / trigger |
| `secure` | data pribadi pelanggan (PII) | ETL (akses sangat terbatas) |

### 9.3 Star schema — fact constellation (3 fakta berbagi dimensi)

**Dimensi**

| Tabel | Kunci | Atribut utama | Catatan |
|---|---|---|---|
| `dim_date` | `date_key` (YYYYMMDD) | tanggal, nama hari, minggu, bulan, kuartal, akhir pekan, **libur nasional/cuti bersama**, periode gajian | dari kalender SKB 3 Menteri |
| `dim_time` | `hour_key` (0–23) | jam, *daypart* (Pagi/Siang/Sore/Malam) | |
| `dim_outlet` | `outlet_key` | kode, nama, kota, karakter area, sistem kasir, jam buka | |
| `dim_product` | `product_key` | kode SKU, nama baku, kategori, panas/dingin, signature, harga, `valid_from`, `valid_to`, `is_current` | **SCD Type 2** — kenaikan harga 1 Agustus tercatat sebagai versi baru (sifat *time-variant* DW) |
| `dim_channel` | `channel_key` | DINE_IN, TAKEAWAY, GOFOOD, GRABFOOD; grup offline/online; tarif komisi | dasar pendapatan bersih untuk Keuangan |
| `dim_payment` | `payment_key` | Tunai, QRIS, Debit, E-Wallet, Platform | |
| `dim_customer` | `customer_key` | `customer_hash` (SHA-256 nomor HP ternormalisasi), member sejak, outlet asal, kelompok usia | **tanpa PII**; PII ada di `secure.customer_pii` |
| `dim_weather_hour` | `weather_hour_key` | kota, tanggal, jam, suhu, curah hujan, `is_raining`, deskripsi cuaca | dari S5 (riil) |
| `dim_review_platform` | `platform_key` | Google Maps, GoFood, GrabFood | |

**Fakta**

| Tabel | Grain (1 baris =) | Ukuran (measure) | Kunci unik alami |
|---|---|---|---|
| `fact_sales_line` | 1 item dalam 1 transaksi/pesanan, semua kanal | qty, harga satuan, gross, diskon, net, komisi | `source_system, source_trx_id, line_no` |
| `fact_transaction` | 1 transaksi/pesanan | jumlah item, gross, net, **waktu tunggu (menit)**, batal? | `source_system, source_trx_id` |
| `fact_review` | 1 ulasan | rating, skor sentimen (−1..1), label, 6 bendera aspek, jumlah kata | `review_id` |

Teks ulasan bersih disimpan terpisah di `dw.review_text` (untuk drill-down), agar tabel fakta tetap ramping.

### 9.4 Data marts (materialized view)

| Mart | Untuk | Isi |
|---|---|---|
| `mart.daily_outlet_kpi` | Direktur, Operasional | pendapatan, transaksi, AOV, waktu tunggu, porsi delivery & minuman dingin, rating, sentimen, cuaca — per outlet per hari |
| `mart.hourly_load` | Operasional | rata-rata transaksi & waktu tunggu per outlet × jam × hari |
| `mart.menu_engineering` | Operasional, Marketing | popularitas × kontribusi pendapatan per menu |
| `mart.customer_voice` | Marketing & CX | sentimen & aspek keluhan per outlet per minggu |
| `mart.weather_effect` | Direktur, Purchasing | penjualan pada kondisi hujan/tidak dan rentang suhu |
| `mart.revenue_by_channel` | Keuangan | gross, komisi, net per kanal |

**Dua lapis per mart.** `mart.mv_<nama>` adalah *materialized view* (hasil agregasi disimpan,
di-refresh `mart.refresh_all()` di akhir setiap batch, `CONCURRENTLY` agar dashboard tetap bisa
membaca). Pengguna membaca `mart.<nama>`, yaitu *view* di atasnya yang menyaring outlet dengan
fungsi yang sama dengan RLS (`gov.visible_outlets`) — karena materialized view tidak mendukung RLS.
Data hari berjalan (realtime) dibaca langsung dari `rt.v_kpi_today`; mart memuat data sampai
batch terakhir (pola serving Lambda). Rekonsiliasi mart vs fakta wajib selisih 0
(`scripts/demo/17_data_mart.sql`).

**Satu snapshot untuk semua mart.** Keenam mart di-refresh berurutan (± 6 detik). Selama itu
tabel fakta dikunci `SHARE MODE`: dashboard tetap bisa membaca, sedangkan INSERT dari jalur
realtime menunggu sampai refresh selesai, sehingga semua mart dibangun dari isi fakta yang sama.
Waktu snapshot disimpan sebagai watermark `MART` di `gov.etl_watermark` dan menjadi batas
rekonsiliasi `pipeline.checks`. *Temuan pengujian (27 Nov 2026):* tanpa kunci ini rekonsiliasi
pernah gagal (selisih Rp22.000 dan 1 item) karena satu transaksi realtime masuk setelah
`mv_daily_outlet_kpi` di-refresh tetapi sebelum `mv_menu_engineering` dan `mv_revenue_by_channel`.

### 9.5 Sumber S1 — skema OLTP `kopinusa_pos.pos`

`outlet`, `product`, `product_price_history`, `member`, `sales_transaction`
(header: `trx_id`, `outlet_code`, `member_id`, `channel`, `payment_method`, `created_at`,
`served_at`, `total_amount`, `status`, `updated_at`), `sales_item`, `event_outbox`.

---

## 10. D. Data Quality & Master Data Management

Brief mewajibkan minimal 3 dimensi; kita mengukur **keenam** dimensi dari materi kuliah.

### 10.1 Katalog aturan (disimpan di `gov.dq_rule`)

| ID | Dimensi | Sumber | Aturan | Ambang | Tindakan bila gagal |
|---|---|---|---|---|---|
| C01 | Completeness | S1 | `payment_method` terisi | ≥ 99% | isi "Tidak diketahui" + tandai |
| C02 | Completeness | S2 | tanggal, menu, qty, harga terisi | ≥ 99% | karantina |
| C03 | Completeness | S4 | teks ulasan terisi | ≥ 85% | simpan sebagai ulasan rating-saja |
| C04 | Completeness | S5 | 24 jam/hari tanpa nilai kosong | 100% | hentikan pipeline |
| V01 | Validity | S1–S3 | 0 < qty ≤ 50 | 100% | karantina |
| V02 | Validity | S4 | rating ∈ {1..5} | 100% | perbaiki teks ("5 bintang" → 5) atau karantina |
| V03 | Validity | S1–S3 | waktu transaksi dalam jam buka & tidak di masa depan | 100% | karantina |
| V04 | Validity | S1, S2 | nomor HP sesuai pola seluler Indonesia setelah normalisasi | ≥ 95% | kosongkan + tandai |
| U01 | Uniqueness | S1 | tidak ada transaksi dobel (outlet, kasir, waktu ±60 dtk, isi sama) | 100% | buang duplikat, catat |
| U02 | Uniqueness | S3 | `order_id` unik lintas file ekspor | 100% | ambil versi terbaru |
| U03 | Uniqueness | S4 | ulasan unik (penulis + teks + outlet + hari) | 100% | buang duplikat |
| U04 | Uniqueness | S1, S2 | satu pelanggan = satu identitas (HP ternormalisasi) | 100% | gabungkan → golden record |
| K01 | Consistency | S2 | `Total = Qty × Harga` | ≥ 99% | hitung ulang + tandai |
| K02 | Consistency | S2–S3 | nama menu terpetakan ke master | ≥ 98% | antrean review steward |
| K03 | Consistency | S4 | nama outlet terpetakan ke master | 100% | antrean review |
| K04 | Consistency | S3 | semua waktu dalam WIB (UTC dikonversi) | 100% | konversi otomatis |
| A01 | Accuracy | S1–S2 | harga sesuai master pada tanggal transaksi (SCD2) | ≥ 98% | tandai selisih |
| A02 | Accuracy | S3 | `subtotal = Σ(qty × harga item)` | ≥ 99% | hitung ulang + tandai |
| T01 | Timeliness | realtime | latensi commit → masuk DW ≤ 1 detik | ≥ 99% event | alert |
| T02 | Timeliness | batch | data DW paling lambat H+1 | 100% | alert |

### 10.2 Cara mengukur ("terukur" menurut kriteria A)

- `skor = baris lolos / baris diperiksa × 100%`, per aturan, per sumber, per run.
- Diukur **dua kali**: pada data mentah (*sebelum*) dan setelah transformasi (*sesudah*).
  Selisihnya = bukti nilai tambah pipeline → tabel & grafik di Laporan Akhir dan halaman
  "Kualitas Data" di dashboard.
- Semua hasil tersimpan di `gov.dq_result` sehingga tren kualitas antar-run bisa dipantau.

### 10.3 Master Data Management

| Entitas | Masalah | Proses MDM | Hasil |
|---|---|---|---|
| Produk | "Kopsu Aren", "KOPI SUSU GULA AREN (ICE)", "⭐ Es Kopi Susu Gula Aren - Best Seller" | 1) cocok tepat ke `ref.product_alias` → 2) cocok setelah normalisasi teks → 3) *fuzzy matching* (rapidfuzz): ≥ 90 otomatis, 75–89 antrean steward, < 75 karantina | `product_code` baku + *match rate* |
| Outlet | "kopinusa tembalang (dkt undip)" | alias + fuzzy | `outlet_code` baku |
| Pelanggan | 0812-3456-7890 / +62812… / 62812… untuk orang yang sama | normalisasi ke E.164 → hash SHA-256 → aturan *survivorship* (tanggal member paling awal, nama/email terbaru yang terisi) | **golden record** `customer_hash` |

---

## 11. E. Data Analytics

### 11.1 Definisi KPI (satu definisi untuk semua departemen)

| KPI | Rumus |
|---|---|
| Pendapatan kotor | Σ `gross_amount` (tidak termasuk batal) |
| Pendapatan bersih | Σ `net_amount` (= kotor − diskon − komisi platform; sudah dihitung saat ETL) |
| Jumlah transaksi | COUNT(DISTINCT transaksi) |
| AOV (rata-rata nilai transaksi) | pendapatan kotor ÷ jumlah transaksi |
| Waktu tunggu rata-rata & % lewat SLA | AVG(`wait_minutes`); % transaksi dengan `wait_minutes` > 8 |
| Porsi delivery | transaksi GoFood + GrabFood ÷ semua transaksi |
| Porsi minuman dingin | qty minuman *Iced* ÷ qty semua minuman |
| Rating rata-rata & indeks sentimen | AVG(rating); %positif − %negatif |
| Tingkat keluhan per aspek | ulasan negatif yang menyebut aspek ÷ semua ulasan |
| Skor kualitas data | §10.2 |
| Akurasi prediksi | MAE dan MAPE pada data uji |

### 11.2 Empat level analitik (materi Arsitektur Data, Pertemuan 2)

| Level | Pertanyaan | Implementasi |
|---|---|---|
| Deskriptif | apa yang terjadi? | ringkasan eksekutif, live monitor |
| Diagnostik | mengapa terjadi? | drill-down jam sibuk × waktu tunggu; korelasi keluhan "antre/lama" dengan beban jam sibuk; efek hujan |
| Prediktif | apa yang akan terjadi? | **regresi linear** (materi DW & BI) pendapatan harian per outlet dengan fitur hari, libur, gajian, suhu, hujan, tren (+ libur semester untuk gerai area kampus); latih Mei–Sep, uji 31 hari terakhir; dievaluasi MAE/MAPE |
| Preskriptif | apa yang harus dilakukan? | rekomendasi berbasis aturan + simulasi *what-if* (geser suhu/hujan → perkiraan permintaan minuman dingin & delivery) |

### 11.3 Halaman dashboard (Streamlit)

| # | Halaman | Menjawab | Level |
|---|---|---|---|
| 0 | Beranda — cara membaca, arsitektur, kesegaran data | — | — |
| 1 | Ringkasan Eksekutif | BQ2 | Deskriptif |
| 2 | Monitoring Realtime | BQ1 | Deskriptif (live) |
| 3 | Operasional & Jam Sibuk | BQ3 | Diagnostik |
| 4 | Menu Engineering | BQ4 | Diagnostik |
| 5 | Suara Pelanggan (hybrid) | BQ6 | Diagnostik |
| 6 | Cuaca, Prediksi & Rekomendasi | BQ5, BQ7 | Prediktif & Preskriptif |
| 7 | Kualitas Data | BQ8 | — |
| 8 | Tata Kelola Data — katalog, lineage, simulasi hak akses (RLS), audit, retensi | — | — |

**Cara kerja keamanan dashboard.** Aplikasi login sebagai `kn_dashboard` (LOGIN NOINHERIT, tanpa
hak sendiri). Setiap query dijalankan di dalam transaksi dengan `SET LOCAL ROLE <persona>`;
persona Manajer Gerai memakai akun `mgr_<outlet>` sehingga RLS hanya meloloskan gerainya. Dashboard
tidak memfilter data sendiri: jika persona tidak berhak, PostgreSQL menolak (`permission denied`)
dan halaman menampilkan peringatan 🔒. Koneksi memakai `application_name = kopinusa_dashboard`
sehingga akses PII lewat dashboard tercatat di `gov.audit_log` lengkap dengan persona dan aplikasinya.

**Temuan saat membangun model prediksi (bahan Laporan Akhir).** Versi pertama model untuk SMG02
(Tembalang, area kampus) menyimpulkan bahwa *hujan menaikkan pendapatan* — bertentangan dengan
gerai lain. Penyebabnya *omitted variable bias*: Juli–Agustus adalah libur semester (mahasiswa
pulang, pendapatan turun ± 30%) dan kebetulan musim kemarau, sehingga model "menuduh" cuaca kering
sebagai penyebab penurunan. Setelah fitur `libur_kampus` ditambahkan untuk gerai ber-`area_type =
campus` (kalender akademik di `dashboard/lib.py`), koefisien hujan SMG02 menjadi −Rp182 rb per jam
hujan (searah dengan gerai lain), efek libur semester terukur −Rp3,95 jt/hari, dan MAPE turun dari
8,2% menjadi 7,2%. Pelajaran: korelasi pada data observasi bisa menyesatkan tanpa konteks bisnis.

---

## 12. F. Data Governance

### 12.1 Domain data & peran (People)

| Domain | Dataset | Data Owner | Data Steward | Data Custodian |
|---|---|---|---|---|
| Penjualan | S1, S2, `fact_sales_line`, `fact_transaction` | Manajer Operasional | Data Analyst (BI) | Data Engineer |
| Produk (master) | `ref.product_*`, `dim_product` | Manajer Operasional | Data Analyst (BI) | Data Engineer |
| Kanal & keuangan | S3, `mart.revenue_by_channel` | Manajer Keuangan | Data Analyst (BI) | Data Engineer |
| Pelanggan & ulasan | S4, member, `dim_customer`, `fact_review`, `secure.customer_pii` | Manajer Marketing & CX | Data Analyst (BI) | Data Engineer |
| Referensi eksternal | S5, kalender libur | Head of Data | Data Analyst (BI) | Data Engineer |

### 12.2 Kebijakan akses — *least privilege* (Policy)

| Role database | Untuk | Hak akses |
|---|---|---|
| `kn_executive` | Direktur | baca seluruh `mart`, `dw` (PII termasking) |
| `kn_outlet_manager` (+ login per outlet, mis. `mgr_smg02`) | Manajer outlet | baca `dw`/`mart` **hanya outletnya** (Row-Level Security) |
| `kn_marketing` | Marketing & CX | baca ulasan, sentimen, `v_customer_masked`, `mart.customer_voice` |
| `kn_finance` | Keuangan | baca fakta penjualan, `mart.revenue_by_channel` |
| `kn_data_steward` | Data Analyst | baca/ubah `gov.*` (status isu, antrean MDM), baca PII untuk verifikasi |
| `kn_etl` | akun layanan pipeline | tulis `staging`, `dw`, `rt`, log `gov` |
| `kn_auditor` | Auditor | baca `gov.audit_log`, kebijakan; tidak bisa mengubah apa pun |

`PUBLIC` dicabut dari semua skema. Semua persona mewarisi `kn_base` (baca skor DQ, katalog,
lineage, kebijakan). Dashboard login sebagai `kn_dashboard` yang **NOINHERIT** (tidak punya hak
sendiri), lalu memakai `SET ROLE` sesuai persona yang dipilih — sehingga saat demo terlihat
langsung bahwa manajer Tembalang hanya melihat data Tembalang.

**Row-Level Security** dipasang pada `dw.fact_transaction`, `dw.fact_sales_line`,
`dw.fact_review`, `dw.review_text`, `dw.dim_outlet`, dan `rt.alert`. Kebijakannya memakai
`gov.visible_outlet_keys(current_user)` yang membaca `gov.user_outlet_access` (pemetaan login
manajer → outlet). `rt.v_kpi_today` memakai `security_invoker` sehingga ikut RLS. Hak teknis
ditulis di `sql/dw/06_access_catalog.sql` (dicabut lalu diberikan ulang setiap migrasi agar
deterministik) dan dapat dibandingkan dengan kebijakan tertulis (`gov.access_policy`) lewat
`gov.v_effective_grants`.

### 12.3 Privasi & keamanan (Technology)

- **Masking:** `v_customer_masked` → nama "B*** S***", HP "0812****7890", email "b***@gmail.com".
- **Pseudonimisasi:** `dim_customer` hanya menyimpan hash; PII asli hanya di `secure.customer_pii`.
- **Akses PII asli:** hanya lewat `gov.read_customer_pii(hash, alasan)` (khusus Data Steward,
  alasan wajib ≥ 10 karakter, selalu tercatat `READ_PII` di audit log).
- **Hak dihapus (UU PDP):** `gov.forget_customer(nomor_hp)` menganonimkan PII pelanggan tanpa
  merusak angka penjualan, lalu mencatat hash-nya di `gov.erasure_register`. Trigger
  `trg_enforce_erasure` menjamin PII itu **tidak bisa terisi lagi** walaupun pipeline memuat
  ulang dari sistem sumber.
- **Rahasia:** password di file `.env` (tidak masuk Git; disediakan `.env.example`).

### 12.4 Kebijakan retensi (`gov.retention_policy`, dijalankan oleh `gov.apply_retention()`)

| ID | Data | Masa simpan | Setelah habis | Dasar |
|---|---|---|---|---|
| RP01 | Fakta transaksi di DW | 10 tahun | arsip (manual, persetujuan Data Owner) | kewajiban penyimpanan dokumen pembukuan (UU KUP) — *pasal diverifikasi saat menulis laporan* |
| RP02 | Raw di Bronze | 2 tahun | hapus partisi (`pipeline/retention.py`) | kebutuhan audit & pemrosesan ulang |
| RP03 | PII pelanggan | selama aktif + 2 tahun tidak aktif | anonimisasi | prinsip pembatasan penyimpanan, UU No. 27 Tahun 2022 (PDP) |
| RP04 | Teks ulasan | 3 tahun | hapus teks, simpan skor | minimisasi data |
| RP05 | Event log realtime | 90 hari | hapus | operasional |
| RP06 | Audit log | 5 tahun | arsip (manual, persetujuan Auditor) | akuntabilitas |
| RP07 | Log karantina | 1 tahun | hapus | payload mentah disimpan secukupnya |

`gov.apply_retention(dry_run, as_of)` bawaannya **dry-run** (hanya menghitung). Parameter
`as_of` mensimulasikan "seandainya hari ini tanggal X" untuk menunjukkan efek kebijakan pada
data 2026; eksekusi sungguhan dengan tanggal simulasi ditolak. Setiap eksekusi tercatat di
`gov.retention_log`.

### 12.5 Metadata, lineage, audit

- **Katalog** `gov.data_catalog`: skema, tabel, kolom, deskripsi, tipe, klasifikasi
  (Publik/Internal/Rahasia/PII), owner, steward, sumber, frekuensi, rujukan retensi —
  ditambah `COMMENT ON` di PostgreSQL.
- **Lineage** `gov.etl_run` & `gov.etl_step_log`: sumber → target, baris masuk/keluar/ditolak, durasi.
- **Provenance** sumber eksternal: `_manifest.json` (URL, waktu ambil, checksum SHA-256).
- **Audit trail** `gov.audit_log` lewat trigger: perubahan harga produk, perubahan master,
  kebijakan, pemetaan akses, akses/perubahan PII — siapa (persona aktif via `gov.actor()` +
  akun login), kapan, nilai lama vs baru. Untuk PII hanya nama kolom yang dicatat, bukan
  nilainya; upsert tanpa perubahan tidak dicatat; tidak ada role yang boleh UPDATE/DELETE
  (append-only).
- **Domain & peran** `gov.data_domain`; **katalog kolom** `gov.v_column_catalog` (dibangun dari
  kamus sistem PostgreSQL + `gov.column_classification`); **kesegaran data**
  `gov.v_data_freshness` untuk beranda dashboard.

---

## 13. Teknologi, layanan & struktur repo

### 13.1 Layanan Docker Compose

| Layanan | Image | Fungsi | Port host |
|---|---|---|---|
| `pos-db` | postgres:17-alpine | sumber S1 (OLTP) + trigger realtime | 5433 |
| `dw-db` | postgres:17-alpine | Data Warehouse, `gov`, `rt` (+ metadata Airflow) | 5434 |
| `mongo` | mongo:8.0 | sumber S4 (ulasan) | 27017 |
| `seed` | image Python proyek | membangkitkan data S1–S4 (sekali jalan, `SEED=2026`) | — |
| `etl` | image Python proyek | menjalankan pipeline batch | — |
| `rt-processor` | image Python proyek | LISTEN/NOTIFY → DW | — |
| `pos-simulator` | image Python proyek | kasir simulasi (transaksi live) | — |
| `dashboard` | image Python proyek | Streamlit | 8501 |
| `airflow` | `kopinusa-airflow` (Airflow 3.3.2 di atas python:3.12-slim; *profile* `airflow`) | orkestrasi DAG (standalone, LocalExecutor); metadata di database `airflow` pada `dw-db` | 8080 |

### 13.2 Struktur repository

```
kopinusa-data-platform/
├── docker-compose.yml · .env.example · README.md
├── docker/            python.Dockerfile (seed/etl/realtime/dashboard) · airflow.Dockerfile
├── sql/pos/           skema sumber S1 + trigger & outbox realtime
├── sql/dw/            00 skema · 01 ref & gov · 02 star schema · 03 realtime
│                      04 governance (role, RLS, privasi, audit, retensi) · 05 data mart
│                      06 hak akses (GRANT) + katalog metadata
├── generator/         pembangkit data sumber ber-seed
├── pipeline/          batch (ETL) · quality · mdm · nlp · retention · checks (pemeriksaan DAG & verifikasi replikasi) · common
├── realtime/          processor (LISTEN/NOTIFY) · pos_simulator · report
├── scripts/           fetch_weather.py · demo/ (skrip bukti governance & mart, screenshot 11–17)
│                      maintenance/ (pembersihan sekali jalan)
├── airflow/          dags/kopinusa_daily_batch.py (DAG 5 task) · start.sh (siapkan DB metadata + login)
├── dashboard/         aplikasi Streamlit: app.py (navigasi + persona) · lib.py (koneksi SET ROLE,
│                      format angka) · views/ (9 halaman) · assets/ (diagram arsitektur)
├── .streamlit/        tema & konfigurasi Streamlit
├── data/external/     snapshot S5 (riil) + kalender libur
├── data/sources/      keluaran generator (Excel, JSON)
├── datalake/          bronze/ silver/ quarantine/
└── docs/              BLUEPRINT, SETUP_LAPTOP, INSTALL, diagram_arsitektur.py
                       (kamus data = gov.v_column_catalog, tampil di dashboard Tata Kelola → Katalog)
```

---

## 14. Pengujian — rencana & hasil

Seluruh uji dijalankan pada 20–21 Nov 2026 di laptop pengembang (Ubuntu 26.04, Docker Compose);
uji ulang 27 Nov 2026 setelah dua perbaikan (§8.2 dan §9.4).
Kolom *Bukti* merujuk nomor screenshot di `dokumen/screenshot/KETERANGAN.md`.

| Uji | Cara | Lulus jika | Hasil | Bukti |
|---|---|---|---|---|
| Fungsional end-to-end | DAG Airflow penuh (5 task) | semua task hijau; 5 sumber masuk DW | ✅ 5 task Success dalam 1 menit; S1–S5 termuat (263.390 transaksi, 4.274 ulasan, cuaca 13.248 jam) | 06, 07, 32 |
| Rekonsiliasi sumber → DW | baris sumber = bersih + karantina + duplikat dibuang (`gov.etl_step_log`) | selisih 0 | ✅ S1: 162.146 = 161.364 + 295 karantina + 487 dobel; S2: 113.036 = 111.883 + 232 karantina + 921 baris kosong/ringkasan/dobel; S4: 4.365 = 4.274 + 21 karantina + 70 dobel | 06, Lineage dashboard |
| Rekonsiliasi DW → mart | `pipeline.checks freshness` (5 ukuran) | selisih 0 | ✅ selisih 0 pada kelima ukuran; tetap 0 saat jalur realtime aktif (27 Nov, setelah kunci refresh §9.4) | 17, 34, 37 |
| Kualitas data | skor raw vs clean per dimensi (`gov.dq_result`) | aturan kritis ≥ ambang sesudah pembersihan | ✅ 0 aturan kritis gagal; rata-rata 86,23% → 98,46%; Consistency 57,8% → 100% | 28, 33 |
| Realtime: latensi | commit POS → diterima processor | p95 < 100 ms | ✅ median 2,00 ms, p95 2,81 ms (uji beban); p95 ujung-ke-ujung 16,56 ms (dashboard) | 10, 20, 23 |
| Realtime: integritas | transaksi POS = event outbox = baris DW + ditolak | sama persis | ✅ 1.103 = 1.103 = 1.082 + 21 (1 dikoreksi batch sebagai dobel) | 20 |
| Realtime: ketahanan | matikan processor, kasir tetap bertransaksi, nyalakan lagi | tidak ada event hilang | ✅ 40 event tertunda diproses lewat *catch-up* outbox | 09 |
| Realtime: beban | burst 300 transaksi; `pg_notification_queue_usage()` | antrean aman, tanpa error | ✅ 300 transaksi sekaligus, antrean NOTIFY 0% dari kapasitas, T01 = 100%; 3 burst × 300 paralel: 900 ID unik tanpa error (setelah perbaikan §8.2) | 10 |
| Konsistensi batch vs realtime | aturan V03 di kedua jalur; batch menjadi penentu akhir | tidak ada transaksi ditolak batch tetapi tersimpan dari realtime | ✅ setelah perbaikan; koreksi dicatat di `rt.batch_correction` | 18, 19 |
| Akses & privasi | query sama sebagai 11 persona; PII; hak dihapus | hanya data yang diizinkan terlihat | ✅ RLS 1 gerai per manajer, PII mentah ditolak semua persona, akses PII tercatat audit | 11–14, 29, 30 |
| Retensi | dry-run RP01–RP07 "seandainya 1-12-2029" | menghitung tanpa menghapus; eksekusi palsu ditolak | ✅ | 15 |
| Prediksi | regresi linear, latih Mei–Sep, uji 31 hari terakhir | MAE/MAPE dilaporkan | ✅ MAPE 4,9–7,7% per gerai; SMG02 7,2% setelah fitur libur kampus | 27 |
| Orkestrasi: kegagalan sumber | MongoDB dimatikan lalu DAG dipicu | ETL tidak berjalan, run ditandai gagal | ✅ `cek_sumber` gagal setelah 3 percobaan; 4 task *upstream_failed* (Try 0) | 35, 35b |
| Replikasi | clone bersih GitHub → `docker compose -p knuji up -d --build` → `python -m pipeline.checks replikasi` | 10 ukuran data identik, 5 aturan tata kelola, mart selisih 0 | ✅ LULUS (juga di clone bersih lingkungan uji terpisah) | 37 |

---

## 15. Benang merah — satu contoh ditelusuri dari awal sampai akhir

Satu transaksi nyata dari data hasil generator (dipilih setelah data dibangkitkan) akan
dipakai di **semua** dokumen dan video. Rencananya:

> Sore hari kerja di outlet **Tembalang (SMG02)**, jam sibuk mahasiswa: pesanan
> **Es Kopi Susu Gula Aren** dengan waktu tunggu di atas SLA, saat hujan; pada hari yang sama
> masuk ulasan bernada "antri lama".

| Dokumen / tahap | Bagaimana contoh ini muncul |
|---|---|
| Proposal | ilustrasi masalah: keluhan antrean tidak pernah dihubungkan dengan data operasional |
| Desain Sistem | dijejaki di DFD: S1 → trigger → rt-processor → `fact_transaction`; S4 → NLP → `fact_review` |
| Implementasi | baris nyata di `dw.fact_transaction` dan `dw.fact_review` (query ditampilkan) |
| Dashboard | heatmap jam sibuk Tembalang + lonjakan keluhan aspek "kecepatan" jam 16–19 |
| Rekomendasi | tambah satu barista pada shift sore di Tembalang |
| Video | demo: memasukkan transaksi live → muncul di dashboard dalam hitungan detik |

---

## 16. Matriks pemenuhan brief (versi awal; versi akhir berisi nomor halaman & gambar bukti)

| Butir brief | Dipenuhi oleh | Bagian |
|---|---|---|
| Masalah bisnis nyata & relevan | KopiNusa multi-outlet, 5 tantangan brief terpetakan | §2 |
| A. Data Sources (min. 2; **A: min. 3**) | 5 sumber, 5 teknologi berbeda | §6 |
| Hybrid (nilai tambah; **A: integrasi terstruktur & tidak terstruktur**) | S4 teks → skor & aspek → join dengan transaksi & cuaca | §6, §8.1, §11 |
| B. Data Integration (ETL/ELT + tools) | ETL Python + ELT SQL, Apache Airflow, CDC realtime | §8 |
| C. Repository (RDB/DW/Lake/Lakehouse) | Data Lake bronze/silver + DW PostgreSQL star schema + marts | §9 |
| D. Data Quality (min. 3 aspek; **A: terukur**) | 6 dimensi, 20 aturan, skor sebelum vs sesudah | §10 |
| E. Analytics (dashboard, laporan, KPI, insight) | 9 halaman, KPI terdefinisi, 4 level analitik | §11 |
| F. Governance (owner, steward, akses, retensi, metadata) | §12.1–§12.5 | §12 |
| Implementasi nyata: diambil → ditransformasi → tersimpan → **analitik realtime** → insight | jalur batch + realtime, dashboard live | §8, §11 |
| **A:** arsitektur jelas & terdokumentasi | pemetaan ke diagram dosen + Lambda + ADR | §7 |
| **A:** prototipe berjalan & dapat direplikasi | Docker Compose, seed tetap, snapshot cuaca di repo, `python -m pipeline.checks replikasi` (LULUS dari clone bersih) | §13, §14, `docs/INSTALL.md` |
| Deliverable 1–7 | lihat peta dokumen | §17 |

---

## 17. Peta 3 dokumen + video + kode

| Deliverable | Isi menurut brief | Diambil dari blueprint |
|---|---|---|
| **1. Proposal** (10–15 hal) | latar belakang, permasalahan bisnis, tujuan, studi literatur, analisis kebutuhan, gambaran solusi EDS | §1–§4, §6 (ringkas), §7.1, + studi literatur |
| **2. Dokumen Desain Sistem** (15–20 hal) | Business Architecture (stakeholder, proses bisnis); Data Architecture (diagram arsitektur, DFD, proses ETL, ERD/model data); Governance Design (ownership, access policy) | §5, §7–§10, §12 |
| **3. Laporan Akhir** (20–30 hal) | pendahuluan, analisis kebutuhan, desain EDS, implementasi, hasil pengujian, evaluasi kualitas data, analisis manfaat bisnis, kesimpulan | semua + hasil Tahap 2–3 |
| Video demo (8–15 mnt) | permasalahan, arsitektur, demonstrasi, output | §15 sebagai alur cerita |
| Video presentasi (15 mnt) | presentasi final | slide dari ketiga dokumen |
| Source code & dataset | repo, dataset/link, panduan deployment | §13 + `docs/INSTALL.md` |

---

## 18. Asumsi & batasan

1. **Data internal disimulasikan** dengan generator ber-seed karena data operasional perusahaan
   nyata bersifat rahasia (dan dilindungi UU PDP). Pola (jam sibuk, akhir pekan, gajian,
   libur, efek cuaca riil) dan masalah kualitas dibuat menyerupai kondisi nyata. Data cuaca
   dan kalender libur adalah **data riil**. Hal ini ditulis terbuka di semua dokumen.
2. Skala prototipe: satu mesin (Docker di laptop). Di produksi: server terpisah, Kafka, Spark
   (bagian rencana pengembangan).
3. Analisis sentimen memakai **leksikon domain** (dapat dijelaskan dan deterministik), bukan
   model deep learning; akurasinya diukur terhadap rating.
4. Nama perusahaan dan outlet fiktif.

---

## 19. Checkpoint Tahap 1 — kamu harus bisa menjawab ini tanpa membaca

1. Sebutkan 5 sumber data, teknologinya, dan mana yang terstruktur, semi, dan tidak terstruktur.
2. Kenapa proyek ini disebut "hybrid", dan **di titik mana** data terstruktur dan tidak terstruktur bertemu?
3. Apa beda jalur batch dan jalur realtime? Kenapa butuh keduanya (pola Lambda)?
4. Kenapa NOTIFY saja tidak cukup, dan apa fungsi tabel outbox?
5. Apa itu grain? Sebutkan grain ketiga tabel fakta.
6. Kenapa `dim_product` memakai SCD Type 2?
7. Sebutkan 6 dimensi kualitas data beserta satu contoh aturan untuk masing-masing.
8. Apa beda Data Owner, Data Steward, dan Data Custodian di KopiNusa?
9. Bagaimana manajer outlet Tembalang dicegah melihat data outlet lain?
10. Jelaskan arsitektur ini dalam 3 menit memakai diagram (latihan untuk video).

---

## Lampiran A — Master produk (`ref.product_master`)

Harga dalam Rupiah. ★ = signature. Harga bertanda ↑ naik per **1 Agustus 2026**
(kenaikan harga susu & mentega) → tercatat sebagai versi baru di `dim_product` (SCD2).

| Kode | Nama baku | Kategori | Suhu | Harga Mei–Jul | Harga mulai 1 Agu |
|---|---|---|---|---|---|
| KN-C01 | Espresso | Kopi | Hot | 18.000 | 18.000 |
| KN-C02 | Americano | Kopi | Hot | 22.000 | 22.000 |
| KN-C03 | Americano | Kopi | Iced | 24.000 | 24.000 |
| KN-C04 | Cappuccino | Kopi | Hot | 28.000 | 28.000 |
| KN-C05 | Caffe Latte | Kopi | Hot | 28.000 | 30.000 ↑ |
| KN-C06 | Caffe Latte | Kopi | Iced | 30.000 | 32.000 ↑ |
| KN-C07 | Es Kopi Susu Gula Aren ★ | Kopi | Iced | 22.000 | 24.000 ↑ |
| KN-C08 | Kopi Susu Pandan ★ | Kopi | Iced | 24.000 | 24.000 |
| KN-C09 | Kopi Tubruk | Kopi | Hot | 15.000 | 15.000 |
| KN-C10 | V60 Manual Brew | Kopi | Hot | 30.000 | 30.000 |
| KN-C11 | Mocha | Kopi | Iced | 32.000 | 32.000 |
| KN-C12 | Caramel Macchiato | Kopi | Iced | 34.000 | 34.000 |
| KN-N01 | Matcha Latte | Non-Kopi | Hot | 28.000 | 28.000 |
| KN-N02 | Matcha Latte | Non-Kopi | Iced | 30.000 | 30.000 |
| KN-N03 | Cokelat | Non-Kopi | Hot | 25.000 | 25.000 |
| KN-N04 | Cokelat | Non-Kopi | Iced | 27.000 | 27.000 |
| KN-N05 | Teh Tarik | Non-Kopi | Hot | 18.000 | 18.000 |
| KN-N06 | Teh Tarik | Non-Kopi | Iced | 20.000 | 20.000 |
| KN-N07 | Lemon Tea | Non-Kopi | Iced | 18.000 | 18.000 |
| KN-N08 | Red Velvet Latte | Non-Kopi | Iced | 28.000 | 28.000 |
| KN-N09 | Air Mineral | Non-Kopi | – | 8.000 | 8.000 |
| KN-F01 | Croissant Butter | Makanan | – | 22.000 | 25.000 ↑ |
| KN-F02 | Pisang Goreng Keju | Makanan | – | 20.000 | 20.000 |
| KN-F03 | Roti Bakar Cokelat Keju | Makanan | – | 22.000 | 22.000 |
| KN-F04 | Kentang Goreng | Makanan | – | 20.000 | 20.000 |
| KN-F05 | Nasi Goreng Kampung | Makanan | – | 32.000 | 32.000 |
| KN-F06 | Mie Goreng Jawa | Makanan | – | 30.000 | 30.000 |
| KN-F07 | Donat Gula | Makanan | – | 10.000 | 10.000 |
| KN-F08 | Cireng Rujak | Makanan | – | 18.000 | 18.000 |
| KN-F09 | Singkong Goreng | Makanan | – | 18.000 | 18.000 |

Harga di aplikasi ojol = harga outlet × 1,2 (dibulatkan ke Rp1.000 terdekat), komisi platform 20%.
