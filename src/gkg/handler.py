"""Titik masuk Lambda ingest_gkg.

Tiga cara dipanggil:
- EventBridge Scheduler tiap jam: event tanpa "slots", proses slot terbaru.
- Manual: event {"slots": ["20261201000000", ...]}.
- Backfill lewat SQS: tiap record berisi body JSON {"slots": [...]}.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone

from gkg.adapters import HttpFetcher, S3Store
from gkg.ingest import run
from gkg.parser import parse_date
from gkg.slots import recent_slots


def _backfill_slots(event) -> list[str] | None:
    """Daftar slot dari event manual atau SQS, atau None kalau bukan event backfill."""
    if not event:
        return None
    if event.get("slots"):
        return list(event["slots"])
    if event.get("Records"):
        slots: list[str] = []
        for record in event["Records"]:
            slots.extend(json.loads(record["body"]).get("slots", []))
        return slots
    return None


def handler(event, context):
    feeds = os.environ.get("FEEDS", "eng,translation").split(",")
    backfill = _backfill_slots(event)
    from_queue = bool(event and event.get("Records"))
    if backfill is not None:
        slots = [parse_date(s) for s in backfill]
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
    if from_queue and summary["not_attempted"]:
        # Lewat SQS tidak ada putaran jadwal berikutnya yang menambal slot ini.
        # Gagal supaya pesan kembali ke antrean. Status missing tidak ikut gagal,
        # karena file yang memang tidak ada di GDELT akan memutar pesan sampai DLQ.
        raise RuntimeError(f"{summary['not_attempted']} slot belum dicoba: {summary}")
    return summary
