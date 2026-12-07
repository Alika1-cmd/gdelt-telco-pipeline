"""Jalankan transform untuk satu tanggal terhadap folder local_s3/.

Pakai: python scripts/run_transform_local.py [YYYY-MM-DD]
Tanpa argumen, memakai tanggal UTC hari ini.
"""
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from gkg.adapters import LocalStore  # noqa: E402
from gkg.slots import curated_key  # noqa: E402
from gkg.transform import transform_day  # noqa: E402

day = date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else datetime.now(timezone.utc).date()
root = Path(__file__).resolve().parent.parent / "local_s3"
store = LocalStore(root)

stats = transform_day(day, ["eng", "translation"], store)
for k, v in stats.items():
    print(f"{k}: {v}")

path = root / curated_key(day)
if path.exists():
    table = pq.read_table(path)
    print(f"\nParquet: {path} ({path.stat().st_size} byte, {table.num_rows} baris)")
    for row in table.to_pylist():
        print(f"  {row['seen_at_utc']:%H:%M} {row['company']:<8} {row['feed']:<11} {row['title']}")
