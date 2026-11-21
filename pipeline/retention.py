"""Eksekusi kebijakan retensi (BLUEPRINT §12.4).

- Kebijakan di database (RP01, RP03-RP07) -> fungsi gov.apply_retention()
- Kebijakan berkas Data Lake (RP02: Bronze 2 tahun) -> dihapus per partisi ingest_date

Bawaan: DRY-RUN (hanya menghitung, tidak menghapus apa pun).

    python -m pipeline.retention                      # dry-run, hari ini
    python -m pipeline.retention --as-of 2029-12-01   # simulasi "seandainya hari ini ..."
    python -m pipeline.retention --apply              # eksekusi sungguhan (hanya tanggal hari ini)
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from datetime import date

from pipeline.common import LAKE, dw_connect

PARTITION = re.compile(r"^ingest_date=(\d{4}-\d{2}-\d{2})$")


def bronze_partitions_older_than(cutoff: date) -> list:
    """Folder bronze/<sumber>/ingest_date=YYYY-MM-DD yang lebih tua dari cutoff."""
    out = []
    for p in sorted((LAKE / "bronze").glob("*/ingest_date=*")):
        m = PARTITION.match(p.name)
        if p.is_dir() and m and date.fromisoformat(m.group(1)) < cutoff:
            out.append(p)
    return out


def main(apply: bool, as_of: date) -> int:
    if apply and as_of != date.today():
        print("Tanggal simulasi (--as-of) hanya boleh untuk dry-run.")
        return 2
    mode = "EKSEKUSI" if apply else "DRY-RUN (tidak ada yang dihapus)"
    print(f"== Retensi data | acuan {as_of} | {mode} ==")
    conn = dw_connect()
    rows = conn.execute("SELECT policy_id, data_object, action, cutoff, affected_rows, note "
                        "FROM gov.apply_retention(%s, %s)", (not apply, as_of)).fetchall()
    rp02_cutoff = None
    for pid, obj, action, cutoff, n, note in rows:
        if pid == "RP02":
            rp02_cutoff = cutoff
            parts = bronze_partitions_older_than(cutoff)
            n = len(parts)
            note = f"{n} partisi bronze lebih tua dari {cutoff}"
            if apply:
                for p in parts:
                    shutil.rmtree(p)
            conn.execute("UPDATE gov.retention_log SET affected_rows = %s WHERE policy_id = 'RP02' "
                         "AND run_at = (SELECT max(run_at) FROM gov.retention_log WHERE policy_id = 'RP02')", (n,))
        print(f"  {pid}  {action:<12} {obj:<45} batas {cutoff}  terkena: {n if n is not None else '-':>6}"
              + (f"  ({note})" if note else ""))
    if apply and rp02_cutoff is not None:
        conn.execute("INSERT INTO gov.audit_log (table_name, operation, row_key, changes) VALUES "
                     "('datalake/bronze', 'RETENTION', '{\"policy_id\": \"RP02\"}', "
                     "jsonb_build_object('cutoff', %s::date))", (rp02_cutoff,))
    conn.commit()
    conn.close()
    print("== Selesai ==")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="eksekusi sungguhan (bawaan: dry-run)")
    ap.add_argument("--as-of", type=date.fromisoformat, default=date.today(), help="tanggal acuan (YYYY-MM-DD)")
    a = ap.parse_args()
    sys.exit(main(a.apply, a.as_of))
