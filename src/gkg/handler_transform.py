"""Titik masuk Lambda transform.

Dua cara dipanggil:
- EventBridge Scheduler sekali sehari: event kosong, proses kemarin (UTC).
- Manual atau backfill: event {"date": "2026-12-06"} atau {"dates": [...]}.
"""
from __future__ import annotations

import json
import os
from datetime import date, datetime, timedelta, timezone

from gkg.adapters import S3Store
from gkg.slots import FEEDS
from gkg.transform import transform_day


def handler(event, context):
    feeds = [f for f in os.environ.get("FEEDS", "eng,translation").split(",") if f]
    unknown = [f for f in feeds if f not in FEEDS]
    if unknown:
        raise ValueError(f"feed tidak dikenal: {unknown}")

    event = event or {}
    if event.get("dates"):
        days = [date.fromisoformat(d) for d in event["dates"]]
    elif event.get("date"):
        days = [date.fromisoformat(event["date"])]
    else:
        days = [(datetime.now(timezone.utc) - timedelta(days=1)).date()]

    store = S3Store(os.environ["BUCKET"])
    results = [transform_day(d, feeds, store) for d in days]
    print(json.dumps(results))  # masuk ke CloudWatch Logs
    failed = [r["date"] for r in results if r["status"] != "ok"]
    if failed:
        # Gagal secara sengaja supaya alarm CloudWatch menyala.
        raise RuntimeError(f"tidak ada data mentah untuk: {failed}")
    return results
