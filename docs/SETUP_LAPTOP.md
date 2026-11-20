# Tahap 0 — Setup Laptop (Ubuntu 26.04)

Panduan ini menyiapkan laptop agar seluruh platform KopiNusa bisa dijalankan dengan
satu perintah `docker compose up`. Kerjakan berurutan; tiap langkah ada perintah cek.

> Screenshot yang ditandai 📸 akan dipakai di bagian **Dokumentasi Instalasi**
> (deliverable wajib brief, bagian Implementasi Prototipe). Simpan di
> `UAS-Final-Project/dokumen/screenshot/setup/`.

Folder proyek:

```
~/Documents/Kuliah/Semester 5/Enterprise Data System/UAS-Final-Project/kopinusa-data-platform
```

Path ini mengandung spasi, jadi selalu pakai tanda kutip saat `cd`:

```bash
cd ~/"Documents/Kuliah/Semester 5/Enterprise Data System/UAS-Final-Project/kopinusa-data-platform"
```

---

## Langkah 1 — Cek sistem

```bash
lsb_release -a        # harus: Ubuntu 26.04 LTS (resolute)
free -h               # RAM: 16 GB
df -h ~               # sisa disk: sisakan minimal 15 GB
```

## Langkah 2 — Hapus paket Docker tidak resmi (jika pernah terpasang)

Perintah ini aman dijalankan walau paketnya tidak ada:

```bash
for pkg in docker.io docker-doc docker-compose docker-compose-v2 docker-buildx podman-docker containerd runc; do
  sudo apt-get remove -y $pkg 2>/dev/null
done
```

## Langkah 3 — Tambahkan repository resmi Docker

Sesuai dokumentasi resmi docs.docker.com (Ubuntu 26.04 "Resolute" didukung resmi):

```bash
sudo apt update
sudo apt install -y ca-certificates curl
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc

sudo tee /etc/apt/sources.list.d/docker.sources <<EOF
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: $(. /etc/os-release && echo "${UBUNTU_CODENAME:-$VERSION_CODENAME}")
Components: stable
Architectures: $(dpkg --print-architecture)
Signed-By: /etc/apt/keyrings/docker.asc
EOF

sudo apt update
```

## Langkah 4 — Pasang Docker Engine + Compose

```bash
sudo apt install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo systemctl enable --now docker
```

## Langkah 5 — Jalankan Docker tanpa `sudo` lalu verifikasi

```bash
sudo usermod -aG docker $USER
```

**Logout lalu login lagi** (atau restart), kemudian:

```bash
docker run hello-world      # 📸 harus muncul "Hello from Docker!"
docker --version            # 📸
docker compose version      # 📸
```

## Langkah 6 — Unduh image lebih awal (hemat waktu besok)

Sambil menunggu, image yang akan dipakai bisa diunduh sekarang (± 1 GB):

```bash
docker pull postgres:17-alpine
docker pull mongo:8.0
docker pull python:3.12-slim
docker images               # 📸
```

## Langkah 7 — Git & GitHub

```bash
sudo apt install -y git
git --version
git config --global user.name  "Robert Aryawan Hartono"
git config --global user.email "EMAIL-GITHUB-KAMU"
git config --global init.defaultBranch main
```

Kalau belum punya SSH key untuk GitHub:

```bash
ssh-keygen -t ed25519 -C "EMAIL-GITHUB-KAMU"     # tekan Enter saja untuk semua pertanyaan
cat ~/.ssh/id_ed25519.pub                         # salin isinya
```

Tempel di GitHub → *Settings → SSH and GPG keys → New SSH key*, lalu tes:

```bash
ssh -T git@github.com       # harus: "Hi <username>! You've successfully authenticated"
```

Buat repository baru di GitHub bernama **kopinusa-data-platform**:
- Visibility: **Private** dulu (supaya tidak disalin teman), ubah ke Public saat pengumpulan 7 Des.
- **Jangan** centang "Add a README" (file sudah ada di laptop).

Lalu dari folder proyek:

```bash
cd ~/"Documents/Kuliah/Semester 5/Enterprise Data System/UAS-Final-Project/kopinusa-data-platform"
git init
git add .
git commit -m "chore: inisialisasi proyek KopiNusa (blueprint + panduan setup + skrip S5)"
git remote add origin git@github.com:USERNAME-KAMU/kopinusa-data-platform.git
git push -u origin main
```

## Langkah 8 — Ambil data riil pertama (Sumber S5: API cuaca)

Ini langkah ETL pertama kita: **Extract** dari REST API, simpan apa adanya di lapisan Bronze.
Cukup Python bawaan Ubuntu, tidak perlu `pip install`:

```bash
cd ~/"Documents/Kuliah/Semester 5/Enterprise Data System/UAS-Final-Project/kopinusa-data-platform"
python3 scripts/fetch_weather.py           # 📸 screenshot output-nya
ls -la data/external/weather/
```

Output yang diharapkan: 3 baris (semarang, surakarta, yogyakarta) dengan
`hari=184/184 jam=4416/4416 ... lengkap=YA`, lalu `SELESAI - semua lengkap & valid.`

Setelah berhasil, simpan ke Git:

```bash
git add data/external/weather
git commit -m "feat(S5): snapshot cuaca Open-Meteo Mei-Okt 2026 + manifest"
git push
```

---

## Masalah yang sering muncul

| Gejala | Penyebab | Solusi |
|---|---|---|
| `permission denied ... docker.sock` | belum logout setelah `usermod` | logout/login, atau `newgrp docker` |
| `Cannot connect to the Docker daemon` | service belum jalan | `sudo systemctl enable --now docker` |
| `E: Unable to locate package docker-ce` | repo belum terbaca | ulangi Langkah 3, cek `cat /etc/apt/sources.list.d/docker.sources` |
| `fetch_weather.py` error `HTTP 400` | parameter API berubah | kirim pesan error-nya ke Claude |
| `fetch_weather.py` timeout | koneksi internet | jalankan ulang; skrip otomatis mencoba 3 kali |

## Lapor balik ke Claude

Kirim pesan singkat berisi:
1. Hasil `docker compose version`
2. Apakah `fetch_weather.py` selesai dengan `lengkap=YA`
3. Username GitHub kamu (untuk ditulis di README)
