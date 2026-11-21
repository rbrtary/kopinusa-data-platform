"""
### KopiNusa — batch harian (BLUEPRINT §8.1)

Orkestrasi jalur **batch** Lambda architecture, dijadwalkan setiap hari pukul **02.00 WIB**
(gerai tutup pukul 23.00, sehingga data satu hari bisnis sudah lengkap).

| # | Task | Isi | Jika gagal |
|---|---|---|---|
| 1 | `cek_sumber` | S1 POS, S2 Excel, S3 JSON, S4 MongoDB, S5 cuaca & referensi bisa dijangkau | ETL tidak dijalankan (tidak ada data setengah jadi) |
| 2 | `etl_batch` | extract → DQ raw → transform + MDM + NLP → DQ clean + gate → load DW → rekonsiliasi speed layer → refresh mart | run tercatat FAILED di `gov.etl_run` |
| 3 | `verifikasi_dq` | run yang dipicu DAG ini SUCCESS dan tidak ada aturan kritis gagal | data tidak dianggap siap dipakai |
| 4 | `cek_kesegaran_mart` | 6 data mart terisi dan cocok dengan tabel fakta (selisih 0) | dashboard berisiko menampilkan angka salah |
| 5 | `laporan_retensi` | dry-run kebijakan retensi RP01–RP07 (hanya menghitung) | — |

Logika ada di modul `pipeline.*` (bisa dijalankan manual tanpa Airflow); DAG ini hanya
mengatur urutan, jadwal, retry, dan pencatatan. Setiap run batch mencatat pemicunya
(`airflow:<run_id>`) di `gov.etl_run.note`, sehingga task 3–4 menilai run yang tepat.
"""

from __future__ import annotations

import os
from datetime import timedelta

import pendulum
from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG

# Lokasi kode proyek & interpreter pipeline (virtualenv terpisah dari Airflow, lihat docker/airflow.Dockerfile)
KOPINUSA_HOME = os.getenv("KOPINUSA_HOME", "/opt/kopinusa")
KOPINUSA_PYTHON = os.getenv("KOPINUSA_PYTHON", "/opt/kopinusa-venv/bin/python")
TRIGGER = "airflow:{{ run_id }}"          # dirender Airflow untuk setiap DAG run

TASK_DOCS = {
    "cek_sumber": "Memastikan kelima sumber dan Data Warehouse bisa dijangkau sebelum ETL dimulai.",
    "etl_batch": "Pipeline batch inkremental (`python -m pipeline.batch`): hanya data/berkas baru sejak run terakhir.",
    "verifikasi_dq": "Membaca `gov.dq_result` run yang dipicu DAG ini: gagal bila ada aturan kritis di bawah ambang.",
    "cek_kesegaran_mart": "Rekonsiliasi 6 data mart dengan tabel fakta sampai saat refresh (harus selisih 0).",
    "laporan_retensi": "Dry-run `gov.apply_retention()` + partisi Bronze: berapa data yang akan terkena kebijakan.",
}

with DAG(
    dag_id="kopinusa_daily_batch",
    description="Batch harian KopiNusa: cek sumber → ETL → verifikasi DQ → kesegaran mart → retensi",
    schedule="0 2 * * *",                                         # 02.00 WIB (zona waktu start_date)
    start_date=pendulum.datetime(2026, 11, 1, tz="Asia/Jakarta"),
    catchup=False,                                                # tidak menjalankan ulang hari-hari yang lewat
    max_active_runs=1,                                            # dua batch tidak boleh berjalan bersamaan
    dagrun_timeout=timedelta(hours=2),
    default_args={
        "owner": "data-engineer",
        "retries": 1,
        "retry_delay": timedelta(minutes=5),
        "execution_timeout": timedelta(minutes=45),
    },
    tags=["kopinusa", "batch", "lambda"],
    doc_md=__doc__,
) as dag:

    def step(task_id: str, module_args: str, **kw) -> BashOperator:
        return BashOperator(
            task_id=task_id,
            bash_command=f'"{KOPINUSA_PYTHON}" -m {module_args}',
            cwd=KOPINUSA_HOME,
            env={"ETL_TRIGGER": TRIGGER, "PYTHONDONTWRITEBYTECODE": "1"},
            append_env=True,                                     # DSN database dari environment container
            doc_md=TASK_DOCS[task_id],
            **kw,
        )

    cek_sumber = step("cek_sumber", "pipeline.checks sources", retries=2, retry_delay=timedelta(minutes=2))
    etl_batch = step("etl_batch", "pipeline.batch")
    # Pemeriksaan bersifat deterministik: mengulang tidak mengubah hasil, jadi tanpa retry.
    verifikasi_dq = step("verifikasi_dq", f'pipeline.checks dq --trigger "{TRIGGER}"', retries=0)
    cek_kesegaran_mart = step("cek_kesegaran_mart", f'pipeline.checks freshness --trigger "{TRIGGER}"', retries=0)
    laporan_retensi = step("laporan_retensi", "pipeline.retention", retries=0)

    cek_sumber >> etl_batch >> verifikasi_dq >> cek_kesegaran_mart >> laporan_retensi
