#!/usr/bin/env python3
"""
S5 - Ekstraksi data cuaca riil dari Open-Meteo Historical Weather API.

Bagian dari: KopiNusa Integrated Data Platform (Final Project EDS)

Apa yang dilakukan skrip ini
----------------------------
1. Memanggil REST API Open-Meteo (data ERA5, tanpa API key) untuk 3 kota
   tempat outlet KopiNusa berada: Semarang, Surakarta, Yogyakarta.
2. Menyimpan respons JSON APA ADANYA (tidak diubah sedikit pun) sebagai
   "snapshot". Prinsip lapisan Bronze: data mentah bersifat immutable,
   supaya bisa diaudit dan diproses ulang kapan saja.
3. Menulis _manifest.json berisi metadata asal-usul (lineage): URL,
   parameter, waktu pengambilan, ukuran file, checksum SHA-256, dan hasil
   cek kelengkapan. Checksum inilah yang membuktikan dosen memakai data
   yang sama persis saat mereplikasi.

Kenapa snapshot di-commit ke repo?
----------------------------------
Data arsip cuaca bisa sedikit direvisi oleh penyedia. Agar hasil replikasi
identik, pipeline memakai snapshot ini, bukan memanggil API setiap kali.
Pengambilan ulang hanya dilakukan secara sadar dengan opsi --force.

Cara pakai (cukup Python 3 bawaan Ubuntu, tanpa pip install):
    python3 scripts/fetch_weather.py
    python3 scripts/fetch_weather.py --force        # ambil ulang

Lisensi data: Open-Meteo.com, Creative Commons Attribution 4.0 (CC BY 4.0).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

API_URL = "https://archive-api.open-meteo.com/v1/archive"

# Koordinat pusat kota (lat, lon). Outlet di kota yang sama memakai data kota tsb.
CITIES = {
    "semarang": (-6.99, 110.42),
    "surakarta": (-7.57, 110.82),
    "yogyakarta": (-7.80, 110.37),
}

START_DATE = "2026-05-01"
END_DATE = "2026-10-31"
TIMEZONE = "Asia/Jakarta"

HOURLY_VARS = [
    "temperature_2m",
    "relative_humidity_2m",
    "precipitation",
    "rain",
    "weather_code",
]
DAILY_VARS = [
    "weather_code",
    "temperature_2m_max",
    "temperature_2m_min",
    "temperature_2m_mean",
    "precipitation_sum",
    "rain_sum",
    "precipitation_hours",
]

USER_AGENT = "KopiNusa-EDS-Student-Project/1.0 (python-urllib)"
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = PROJECT_ROOT / "data" / "external" / "weather"


def build_url(lat: float, lon: float, start: str, end: str) -> str:
    params = {
        "latitude": lat,
        "longitude": lon,
        "start_date": start,
        "end_date": end,
        "hourly": ",".join(HOURLY_VARS),
        "daily": ",".join(DAILY_VARS),
        "timezone": TIMEZONE,
    }
    return API_URL + "?" + urllib.parse.urlencode(params, safe=",/")


def http_get(url: str, retries: int = 3, timeout: int = 60) -> bytes:
    """GET dengan retry + backoff sederhana (1s, 2s, 4s)."""
    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:  # 4xx/5xx
            body = exc.read().decode("utf-8", errors="replace")[:300]
            last_error = RuntimeError(f"HTTP {exc.code}: {body}")
            if 400 <= exc.code < 500 and exc.code != 429:
                break  # kesalahan parameter: tidak perlu diulang
        except (urllib.error.URLError, TimeoutError) as exc:
            last_error = exc
        wait = 2 ** (attempt - 1)
        print(f"   ! percobaan {attempt} gagal ({last_error}); coba lagi {wait}s ...")
        time.sleep(wait)
    raise RuntimeError(f"Gagal mengambil data: {last_error}")


def count_nulls(block: dict, variables: list[str]) -> dict[str, int]:
    return {v: sum(1 for x in block.get(v, []) if x is None) for v in variables}


def validate(payload: dict, start: str, end: str) -> dict:
    """Cek kelengkapan & validitas dasar (dimensi DQ: Completeness, Validity)."""
    if "error" in payload and payload.get("error"):
        raise ValueError(f"API mengembalikan error: {payload.get('reason')}")
    for key in ("hourly", "daily"):
        if key not in payload:
            raise ValueError(f"Respons tidak memiliki blok '{key}'")

    n_days = (datetime.fromisoformat(end) - datetime.fromisoformat(start)).days + 1
    hourly, daily = payload["hourly"], payload["daily"]
    n_hours_got, n_days_got = len(hourly.get("time", [])), len(daily.get("time", []))

    temps = [t for t in hourly.get("temperature_2m", []) if t is not None]
    precip = daily.get("precipitation_sum", [])
    report = {
        "expected_days": n_days,
        "received_days": n_days_got,
        "expected_hours": n_days * 24,
        "received_hours": n_hours_got,
        "null_hourly": count_nulls(hourly, HOURLY_VARS),
        "null_daily": count_nulls(daily, DAILY_VARS),
        "temperature_min_c": min(temps) if temps else None,
        "temperature_max_c": max(temps) if temps else None,
        "rainy_days_ge_1mm": sum(1 for p in precip if p is not None and p >= 1.0),
        # Validitas: suhu permukaan di Jawa Tengah wajar 15..40 derajat C
        "temperature_out_of_range": sum(1 for t in temps if not (15.0 <= t <= 40.0)),
    }
    report["complete"] = (
        n_days_got == n_days
        and n_hours_got == n_days * 24
        and sum(report["null_hourly"].values()) == 0
        and sum(report["null_daily"].values()) == 0
    )
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description="Ambil snapshot cuaca Open-Meteo (S5).")
    ap.add_argument("--start", default=START_DATE)
    ap.add_argument("--end", default=END_DATE)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--force", action="store_true", help="timpa snapshot yang sudah ada")
    args = ap.parse_args()

    args.out.mkdir(parents=True, exist_ok=True)
    manifest_path = args.out / "_manifest.json"
    manifest = {
        "source_id": "S5",
        "source_name": "Open-Meteo Historical Weather API (ERA5 reanalysis)",
        "endpoint": API_URL,
        "license": "CC BY 4.0 - Weather data by Open-Meteo.com",
        "period": {"start": args.start, "end": args.end, "timezone": TIMEZONE},
        "hourly_variables": HOURLY_VARS,
        "daily_variables": DAILY_VARS,
        "files": [],
    }

    print(f"S5 Open-Meteo | periode {args.start} s.d. {args.end} | tujuan: {args.out}")
    all_ok = True
    for city, (lat, lon) in CITIES.items():
        fname = f"open_meteo_{city}_{args.start}_{args.end}.json"
        fpath = args.out / fname
        url = build_url(lat, lon, args.start, args.end)

        if fpath.exists() and not args.force:
            raw = fpath.read_bytes()
            status = "dilewati (snapshot sudah ada)"
            fetched_at = None
        else:
            print(f" - mengambil {city} ...")
            raw = http_get(url)
            fpath.write_bytes(raw)  # simpan apa adanya (Bronze)
            status = "diambil dari API"
            fetched_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
            time.sleep(1)  # sopan terhadap layanan gratis

        payload = json.loads(raw)
        report = validate(payload, args.start, args.end)
        all_ok &= report["complete"] and report["temperature_out_of_range"] == 0

        manifest["files"].append({
            "city": city,
            "latitude": lat,
            "longitude": lon,
            "file": fname,
            "url": url,
            "fetched_at_utc": fetched_at,
            "bytes": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest(),
            "quality_check": report,
        })
        print(
            f"   {city:<11} {status:<30} hari={report['received_days']:>3}/"
            f"{report['expected_days']} jam={report['received_hours']:>4}/"
            f"{report['expected_hours']} suhu={report['temperature_min_c']}-"
            f"{report['temperature_max_c']}C hari_hujan={report['rainy_days_ge_1mm']} "
            f"lengkap={'YA' if report['complete'] else 'TIDAK'}"
        )

    # Pertahankan waktu pengambilan lama bila snapshot hanya dibaca ulang.
    if manifest_path.exists():
        old = {f["file"]: f for f in json.loads(manifest_path.read_text()).get("files", [])}
        for f in manifest["files"]:
            if f["fetched_at_utc"] is None and f["file"] in old:
                f["fetched_at_utc"] = old[f["file"]].get("fetched_at_utc")

    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
    print(f"Manifest: {manifest_path}")
    print("SELESAI - semua lengkap & valid." if all_ok else "PERHATIAN - ada data tidak lengkap/tidak valid.")
    return 0 if all_ok else 2


if __name__ == "__main__":
    sys.exit(main())
