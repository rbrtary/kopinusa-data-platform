# Dataset KopiNusa Integrated Data Platform (SEED=2026)

Paket ini berisi seluruh data sumber yang dipakai prototipe, persis seperti yang dihasilkan
instalasi (`docker compose up -d --build`). Periode data: 1 Mei–31 Oktober 2026.

Menjalankan platform **tidak memerlukan** paket ini: layanan `seed` membangkitkan ulang data yang
identik dari generator ber-seed (`SEED=2026`), dan hasilnya diverifikasi dengan
`docker compose run --rm --no-deps etl python -m pipeline.checks replikasi`. Paket ini disediakan
agar dataset dapat diperiksa langsung (Excel, CSV, JSON) tanpa menjalankan Docker.

| Sumber | Berkas | Isi |
|---|---|---|
| S1 POS modern (4 gerai) | `data/sources/pos/*.csv` | outlet, product, product_price_history, member (5.059), sales_transaction (162.146), sales_item (286.764); dimuat ke PostgreSQL `kopinusa_pos` |
| S2 Kasir lama (SLO02, YGY01) | `data/sources/legacy_pos_exports/*/*.xlsx` | 12 berkas bulanan, 112.674 baris item (header berbeda per gerai) |
| S3 GoFood & GrabFood | `data/sources/delivery_exports/*/*.json` | 12 berkas bulanan, 38.768 pesanan unik (skema berbeda per platform) |
| S4 Ulasan pelanggan | `data/sources/reviews/reviews.jsonl` | 4.365 dokumen teks; dimuat ke MongoDB `kopinusa_cx.reviews` |
| S5 Cuaca & referensi (riil) | `data/external/weather/*.json`, `data/external/reference/*.csv` | Open-Meteo 3 kota × 184 hari × 24 jam (provenance di `_manifest.json`), libur nasional 2026, alias kurasi |

Masalah kualitas data yang sengaja ditanam beserta jumlahnya tercatat di
`data/sources/_generation_report.json`. Checksum SHA-256 setiap berkas ada di `SHA256SUMS.txt`.

Data S1–S4 sepenuhnya fiktif: nama, nomor HP, dan email pelanggan dibangkitkan acak dan tidak
mewakili orang nyata. Data cuaca: Open-Meteo.com, lisensi CC BY 4.0.
