# Panduan Instalasi & Replikasi — KopiNusa Integrated Data Platform

Panduan ini menjalankan seluruh platform dari nol di komputer lain dan **membuktikan** hasilnya
identik dengan lingkungan pengembang. Waktu yang dibutuhkan ± 20–30 menit pada percobaan pertama
(build image ± 6 menit, seed ± 5 menit, ETL penuh ± 5–15 menit tergantung spesifikasi komputer).
Selama itu `docker compose up` terlihat diam — itu normal, Docker sedang menunggu tiap tahap selesai.

**Ringkasnya, tiga perintah:**

```bash
git clone https://github.com/rbrtary/kopinusa-data-platform.git && cd kopinusa-data-platform
docker compose up -d --build
docker compose run --rm --no-deps etl python -m pipeline.checks replikasi    # harus: HASIL: LULUS
```

---

## 1. Prasyarat

| Kebutuhan | Minimum | Catatan |
|---|---|---|
| Sistem operasi | Linux 64-bit | Diuji di Ubuntu 26.04 LTS. macOS / Windows (Docker Desktop + WSL2) seharusnya berjalan, tetapi tidak diuji. |
| Docker Engine + Compose v2 | Docker 24+, perintah `docker compose` | Diuji dengan Docker Engine 29.10.0 dan Compose v5.8.0. Cara memasang di Ubuntu: [`SETUP_LAPTOP.md`](SETUP_LAPTOP.md). |
| Git | versi apa pun | untuk `git clone` |
| RAM | 8 GB (tanpa Airflow) | 16 GB dianjurkan bila Airflow juga dinyalakan |
| Disk kosong | ± 10 GB | image Docker + volume database + data lake |
| Internet | saat instalasi pertama | mengunduh image Docker & paket Python. Data cuaca (Open-Meteo) **sudah disertakan** di repo, jadi tidak perlu API. |
| Port bebas | 5433, 5434, 27017, 8501 (+ 8080 untuk Airflow) | lihat §7 bila bentrok |

Cek cepat:

```bash
docker --version && docker compose version && git --version
docker run --rm hello-world          # harus tampil "Hello from Docker!" tanpa sudo
```

## 2. Instalasi

```bash
git clone https://github.com/rbrtary/kopinusa-data-platform.git
cd kopinusa-data-platform

# (opsional) ubah password / UID. Tanpa .env pun platform berjalan dengan nilai bawaan.
cp .env.example .env
```

> **Khusus Linux:** container menulis berkas ke folder `data/` dan `datalake/` atas nama user
> laptop agar berkas tetap milik Anda. Nilai bawaannya UID/GID **1000** (user pertama di Ubuntu).
> Bila `id -u` atau `id -g` di komputer Anda bukan 1000, isi `HOST_UID` dan `HOST_GID` di `.env`
> dengan hasil kedua perintah itu.

Jalankan seluruh platform:

```bash
docker compose up -d --build
```

Yang terjadi, berurutan dan otomatis (Docker menunggu tiap tahap selesai/sehat):

```
pos-db, mongo, dw-db  (sistem sumber + Data Warehouse, menunggu "healthy")
   └─► seed           membangkitkan data sumber S1–S4 (SEED=2026) lalu mengisi POS & MongoDB  ± 1–5 menit
         └─► etl      batch penuh: extract → DQ → transform + MDM + NLP → load DW → data mart  ± 5–15 menit
               └─► rt-processor + pos-simulator   jalur realtime (transaksi live tiap 2–6 detik)
dashboard             Streamlit di http://localhost:8501
```

Pantau sampai kedua pesan berikut muncul. `logs -f` terus menunggu baris baru walaupun container
sudah selesai, jadi setelah pesan itu muncul tekan `Ctrl+C` (container tidak ikut berhenti):

```bash
docker compose logs -f seed     # tunggu: "Sumber data siap."
docker compose logs -f etl      # tunggu: "== Selesai: run #1 SUCCESS (pemicu: manual) =="
```

Cek status:

```bash
docker compose ps -a
```

| Service | Status yang benar |
|---|---|
| `pos-db`, `dw-db`, `mongo` | `Up … (healthy)` |
| `rt-processor`, `pos-simulator`, `dashboard` | `Up` |
| `seed`, `etl` | `Exited (0)` — memang sekali jalan |

## 3. Verifikasi replikasi (satu perintah)

```bash
docker compose run --rm --no-deps etl python -m pipeline.checks replikasi
```

Perintah ini membandingkan hasil instalasi dengan angka yang diharapkan. Karena data historis
dibangkitkan generator ber-seed tetap (`SEED=2026`) dan snapshot cuaca riil ikut di repo,
**hasilnya harus sama persis di komputer mana pun**. Transaksi realtime (mulai saat instalasi)
dikecualikan, jadi pemeriksaan tetap valid walaupun platform sudah berjalan berhari-hari.

Contoh keluaran yang benar (dipotong):

```
== Verifikasi replikasi: hasil instalasi vs angka yang diharapkan (SEED=2026) ==
  [OK   ] run batch penuh terakhir           run #1 SUCCESS
  -- data (harus sama persis di komputer mana pun)
  [OK   ] transaksi sumber S1                diharapkan 162.146 | hasil 162.146
  [OK   ] transaksi di DW (semua sumber)     diharapkan 263.390 | hasil 263.390
  [OK   ] pendapatan kotor Mei-Okt (Rp)      diharapkan 13.366.379.000 | hasil 13.366.379.000
  [OK   ] pelanggan golden record (MDM)      diharapkan 6.100 | hasil 6.100
  [OK   ] rata-rata skor DQ raw (run penuh terakhir) diharapkan 86,23% | hasil 86,23%
  -- tata kelola (ditegakkan PostgreSQL)
  [OK   ] Manajer Tembalang hanya melihat 1 gerai (RLS) diharapkan 1 | hasil 1
  [OK   ] Marketing ditolak membaca transaksi diharapkan DITOLAK | hasil DITOLAK
  ...
  [OK   ] rekonsiliasi pendapatan kotor      mart 13.366.379.000 | fakta 13.366.379.000 | selisih 0
  ...
== HASIL: LULUS - instalasi identik dengan lingkungan pengembang ==
```

Ada tiga kelompok pemeriksaan: (1) **10 ukuran data** dari sumber POS sampai Data Warehouse dan
skor kualitas data; (2) **5 aturan tata kelola** (Row-Level Security, hak akses per persona, PII)
yang ditegakkan database; (3) **rekonsiliasi data mart** dengan tabel fakta (selisih harus 0).

## 4. Memakai platform

| Apa | Cara |
|---|---|
| Dashboard 9 halaman | buka **http://localhost:8501**, pilih persona di sidebar (Direktur, Manajer Gerai, Marketing & CX, Keuangan, Data Steward, Auditor) |
| Laporan jalur realtime | `docker compose exec rt-processor python -m realtime.report` |
| Demo tata kelola & data mart | skrip `scripts/demo/11_…` s.d. `17_…`, perintahnya di [`README.md`](../README.md) |
| Batch ulang (inkremental) | `docker compose run --rm --no-deps etl python -m pipeline.batch` |
| Pemeriksaan sumber / DQ / mart | `docker compose run --rm --no-deps etl python -m pipeline.checks sources` (atau `dq`, `freshness`) |

Simulator kasir hanya bertransaksi saat gerai buka (**07.00–23.00 WIB**); di luar jam itu log
`pos-simulator` menampilkan "semua outlet tutup - simulator menunggu jam buka". Itu normal.

> Gunakan selalu `--no-deps` pada `docker compose run`, agar Docker tidak ikut menjalankan ulang
> `seed` dan `etl` (dependensi layanan tersebut).

## 5. Orkestrasi Apache Airflow (opsional)

Airflow memakai *profile* tersendiri sehingga tidak ikut menyala pada `docker compose up` biasa.

```bash
docker compose --profile airflow build airflow      # sekali saja, ± 5–10 menit
docker compose --profile airflow up -d airflow
docker compose logs -f airflow                      # tunggu "Airflow is ready" lalu
                                                    # "Uvicorn running on http://0.0.0.0:8080"
```

1. Buka **http://localhost:8080**, login user `admin`, password `kopinusa_airflow`
   (atau nilai `AIRFLOW_ADMIN_PASSWORD` di `.env`).
2. Klik ikon jam `+00:00` di kiri bawah → pilih **Asia/Jakarta** (tampilan waktu WIB).
3. Buka DAG `kopinusa_daily_batch` → aktifkan toggle di sebelah nama DAG → tombol **Trigger**.
4. Kelima task (`cek_sumber → etl_batch → verifikasi_dq → cek_kesegaran_mart → laporan_retensi`)
   menjadi hijau dalam ± 1 menit. Log tiap task: klik kotak task di grid → tab **Logs**.

Saat toggle pertama kali diaktifkan, Airflow langsung menjalankan **satu** run untuk jadwal 02.00
yang sudah lewat (`catchup=False`, tidak mengulang hari-hari sebelumnya). Peringatan
`SimpleAuthManager is active …` dan `Standalone is for development purposes only` di log adalah
normal untuk prototipe satu komputer.

## 6. Menyalakan, mematikan, membersihkan

Layanan memakai `restart: unless-stopped`: setelah komputer di-restart, platform **menyala lagi
otomatis** — kecuali Anda sendiri yang menghentikannya.

| Tujuan | Perintah |
|---|---|
| Matikan semuanya (tetap mati walau komputer di-restart; data aman) | `docker compose --profile airflow stop` |
| Nyalakan lagi | `docker compose up -d --no-deps pos-db mongo dw-db rt-processor pos-simulator dashboard` (+ `docker compose --profile airflow up -d airflow` bila perlu); `--no-deps` mencegah seed & ETL penuh ikut berjalan ulang |
| Hapus container & semua image yang dipakai proyek (data database tetap) | `docker compose --profile airflow down --rmi all` |
| Hapus **semuanya** termasuk isi database | `docker compose --profile airflow down -v --rmi all` lalu `docker builder prune` (cache build) |

> `-v` menghapus volume database. Data bisa dibangkitkan ulang dengan `docker compose up -d --build`
> (hasilnya identik, lihat §3), tetapi transaksi realtime yang sudah terkumpul akan hilang.

## 7. Pemecahan masalah

Semua kasus di bawah benar-benar terjadi selama pengembangan.

| Gejala | Penyebab | Solusi |
|---|---|---|
| Dashboard: *"Data warehouse belum siap … Temporary failure in name resolution"* | container database mati (mis. setelah restart dengan versi compose lama) | `docker compose up -d pos-db mongo dw-db` lalu `docker compose up -d --no-deps --force-recreate rt-processor pos-simulator dashboard` |
| `docker compose ps` menunjukkan database `Exited (255)` | komputer dimatikan paksa / Docker berhenti mendadak | sama seperti baris di atas |
| `bind: address already in use` saat `up` | port 5433/5434/27017/8501/8080 dipakai program lain (sering: PostgreSQL lokal) | hentikan program itu (`sudo systemctl stop postgresql`) atau ubah angka port **kiri** di `ports:` pada `docker-compose.yml` |
| `permission denied` saat seed menulis `data/sources` | UID/GID komputer bukan 1000 | isi `HOST_UID`/`HOST_GID` di `.env` dengan `id -u` / `id -g`, lalu `docker compose up -d --build` |
| `permission denied … docker.sock` | user belum anggota grup `docker` | `sudo usermod -aG docker $USER`, logout lalu login lagi ([`SETUP_LAPTOP.md`](SETUP_LAPTOP.md)) |
| `docker compose run etl …` ikut menjalankan seed & ETL penuh | tanpa `--no-deps`, dependensi ikut dijalankan | tambahkan `--no-deps` |
| `docker compose start rt-processor` ikut menjalankan ulang seed & ETL penuh (± 2 menit) | `start` juga menyalakan layanan di `depends_on` | `docker compose up -d --no-deps rt-processor` |
| `UniqueViolation … sales_transaction_pkey` saat `--burst` | simulator versi sebelum 28 Nov (nomor urut tidak atomik) | `docker compose build seed` lalu `docker compose up -d --no-deps --force-recreate pos-simulator` |
| Log Airflow berhenti dengan `getpwuid(): uid not found` | image Airflow dibangun dari versi sebelum perbaikan | `docker compose --profile airflow build airflow` lalu `up -d airflow` |
| Perubahan kode tidak terlihat | image lama masih dipakai | `docker compose build` lalu `docker compose up -d --no-deps --force-recreate <service>` |
| `pipeline.checks replikasi` GAGAL pada ukuran data | data sumber berbeda dari bawaan (mis. `SEED` atau berkas `data/` diubah) | instal ulang bersih: `docker compose down -v`, hapus folder `data/sources` dan isi `datalake/`, lalu §2 |

## 8. Di mana datanya tersimpan

| Lokasi | Isi | Ikut di Git? |
|---|---|---|
| `data/external/` | snapshot cuaca Open-Meteo (riil) + kalender libur & alias referensi | ya |
| `data/sources/` | keluaran generator (CSV POS, Excel kasir lama, JSON GoFood/GrabFood, ulasan JSONL) | tidak (dibangkitkan ulang deterministik) |
| `dataset/dataset_kopinusa_seed2026.zip` | salinan siap periksa `data/sources/` + `data/external/` (SEED=2026) dengan keterangan & checksum; tidak dipakai saat instalasi | ya |
| `datalake/` | Bronze (mentah), Silver (bersih, Parquet), Quarantine | tidak |
| volume Docker `kopinusa_pos_data`, `kopinusa_dw_data`, `kopinusa_mongo_data` | isi database POS, Data Warehouse (+ metadata Airflow), MongoDB | tidak |

## 9. Catatan uji replikasi

Tiga uji dari *clone* bersih GitHub ke database kosong, 21 dan 28 Nov 2026:

| Uji | Lingkungan | Durasi | Hasil `pipeline.checks replikasi` |
|---|---|---|---|
| 1 | lingkungan uji terpisah, commit `8cc408e` | seed ± 1 menit, ETL ± 2 menit | **LULUS** |
| 2 | laptop pengembang (Ubuntu 26.04, 16 GB RAM), commit `aed33cf`, proyek terpisah `docker compose -p knuji` | build ± 6 menit, seed ± 5 menit, ETL ± 14 menit | **LULUS** (screenshot 37) |
| 3 | laptop pengembang, commit `c8921ca` (versi final), proyek terpisah `docker compose -p knuji` | seed ± 5 menit, ETL ± 15 menit | **LULUS** |

Ketiga uji menghasilkan angka identik dengan instalasi pengembang (screenshot 04, 07, 22):
162.146 transaksi POS, 263.390 transaksi di Data Warehouse, Rp13.366.379.000 pendapatan kotor
Mei–Oktober, 6.100 pelanggan *golden record*, dan skor DQ raw 86,23%. Pada uji 2, 255 transaksi
realtime sudah masuk selama pengujian dan verifikasi tetap LULUS (data live dikecualikan). Pada uji 3,
rekonsiliasi kelima ukuran mart selisih 0 walaupun 364 transaksi realtime masuk sesudah refresh, dan
dua uji beban `--burst 300` yang berjalan bersamaan dengan `pos-simulator` selesai tanpa error.

Untuk mengulang uji ini tanpa mengganggu instalasi utama (port harus bebas):

```bash
docker compose --profile airflow stop                 # di folder instalasi utama
git clone https://github.com/rbrtary/kopinusa-data-platform.git ~/kn-uji-replikasi
cd ~/kn-uji-replikasi
docker compose -p knuji up -d --build
docker compose -p knuji run --rm --no-deps etl python -m pipeline.checks replikasi
docker compose -p knuji down -v && cd ~ && rm -rf ~/kn-uji-replikasi   # bersihkan
```
