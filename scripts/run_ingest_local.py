"""Jalankan logika ingest_gkg di laptop terhadap GDELT asli, hasil ke folder local_s3/.

Contoh:
    python scripts/run_ingest_local.py            # 2 slot terbaru, dua feed
    python scripts/run_ingest_local.py 4          # 4 slot terbaru
"""
import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from gkg.adapters import HttpFetcher, LocalStore  # noqa: E402
from gkg.ingest import process_slot  # noqa: E402
from gkg.slots import recent_slots, slot_ts, stats_key  # noqa: E402

n = int(sys.argv[1]) if len(sys.argv) > 1 else 2
store = LocalStore("local_s3")
fetcher = HttpFetcher()
t_all = time.monotonic()

for slot in recent_slots(datetime.now(timezone.utc), n, timedelta(minutes=30)):
    for feed in ["eng", "translation"]:
        status = process_slot(feed, slot, fetcher, store)
        s = store.get_json(stats_key(feed, slot)) or {}
        print(f"{slot_ts(slot)} {feed:11} {status:8} "
              f"{s.get('bytes', 0) / 1e6:5.1f} MB  {s.get('seconds', 0):6.1f} s  "
              f"baris={s.get('rows_scanned', '-')} cocok={s.get('rows_matched', '-')} "
              f"{s.get('error', '')}", flush=True)

print(f"total {time.monotonic() - t_all:.1f} s")
for p in sorted(Path("local_s3/raw/gkg_matches").rglob("*.jsonl")):
    for line in p.read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        tone = "  n/a" if r["tone"] is None else f"{r['tone']:+.2f}"
        print(f"  {r['company']:8} {r['matched_in']:5} {tone} {r['source']} | {r['title']}")
