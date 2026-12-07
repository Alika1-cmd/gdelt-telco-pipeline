"""Titik masuk Lambda ingest_gkg.

Dua cara dipanggil:
- EventBridge Scheduler tiap jam: event tanpa "slots", proses slot terbaru.
- Backfill (M5): event {"slots": ["20261201000000", ...]}.
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

from gkg.adapters import HttpFetcher, S3Store
from gkg.ingest import run
from gkg.parser import parse_date
from gkg.slots import recent_slots


def handler(event, context):
    feeds = os.environ.get("FEEDS", "eng,translation").split(",")
    if event and event.get("slots"):
        slots = [parse_date(s) for s in event["slots"]]
    else:
        n = int(os.environ.get("LOOKBACK_SLOTS", "12"))
        lag = timedelta(minutes=int(os.environ.get("LAG_MINUTES", "30")))
        slots = recent_slots(datetime.now(timezone.utc), n, lag)

    summary = run(
        slots,
        feeds,
        HttpFetcher(),
        S3Store(os.environ["BUCKET"]),
        time_left_s=lambda: context.get_remaining_time_in_millis() / 1000,
    )
    print(summary)  # masuk ke CloudWatch Logs
    if summary["error"]:
        # Gagal secara sengaja supaya metrik Errors dan alarm CloudWatch menyala.
        # Slot yang sukses sudah tersimpan, slot error dicoba lagi di putaran berikutnya.
        raise RuntimeError(f"{summary['error']} slot gagal: {summary}")
    return summary
