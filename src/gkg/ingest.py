"""Logika ingest: unduh satu file GKG, saring, tulis hasil dan statistik.

Tidak ada import AWS di sini. Pengunduh (fetcher) dan penyimpan (store)
dioper dari luar, jadi tes bisa memakai versi palsu.
"""
from __future__ import annotations

import io
import json
import time
import zipfile
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Callable, Iterable, Protocol

from gkg.parser import FILTER_VERSION, filter_lines
from gkg.slots import file_url, matches_key, slot_ts, stats_key


class Fetcher(Protocol):
    def fetch(self, url: str) -> bytes | None:
        """Kembalikan isi file, atau None kalau file belum ada (404)."""


class Store(Protocol):
    def get_json(self, key: str) -> dict | None: ...
    def put_bytes(self, key: str, data: bytes, content_type: str) -> None: ...


def _read_zip_lines(data: bytes) -> Iterable[str]:
    # Dibaca per baris supaya isi file tidak pernah utuh di memori. Baris masih
    # berakhiran "\n"; filter_lines yang membuangnya.
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        with zf.open(zf.namelist()[0]) as raw:
            yield from io.TextIOWrapper(raw, encoding="utf-8", errors="replace", newline="\n")


def _matches_jsonl(matches) -> bytes:
    rows = []
    for m in matches:
        row = asdict(m)
        row["seen_at_utc"] = m.seen_at_utc.isoformat()
        rows.append(json.dumps(row, ensure_ascii=False, sort_keys=True))
    return ("\n".join(rows) + ("\n" if rows else "")).encode("utf-8")


def process_slot(feed: str, slot: datetime, fetcher: Fetcher, store: Store,
                 now: datetime | None = None) -> str:
    """Proses satu file. Kembalikan status: skipped, ok, missing, atau error."""
    skey = stats_key(feed, slot)
    existing = store.get_json(skey)
    # Slot dianggap selesai hanya kalau berstatus ok dan disaring dengan versi
    # filter yang sekarang. Statistik lama tanpa filter_version ikut diproses ulang.
    if (existing and existing.get("status") == "ok"
            and existing.get("filter_version") == FILTER_VERSION):
        return "skipped"

    stats = {
        "feed": feed,
        "slot": slot_ts(slot),
        "filter_version": FILTER_VERSION,
        "processed_at": (now or datetime.now(timezone.utc)).isoformat(),
    }
    t0 = time.monotonic()
    try:
        data = fetcher.fetch(file_url(feed, slot))
        if data is None:
            stats["status"] = "missing"
        else:
            matches, scan = filter_lines(_read_zip_lines(data))
            # Tulis hasil dulu, statistik terakhir. Statistik berstatus ok
            # menjadi penanda bahwa slot ini sudah lengkap.
            store.put_bytes(matches_key(feed, slot), _matches_jsonl(matches),
                            "application/x-ndjson")
            stats.update(asdict(scan), status="ok", bytes=len(data))
    except Exception as e:  # dicatat per slot, slot lain tetap jalan
        stats.update(status="error", error=f"{type(e).__name__}: {e}"[:500])
    stats["seconds"] = round(time.monotonic() - t0, 3)
    store.put_bytes(skey, json.dumps(stats).encode("utf-8"), "application/json")
    return stats["status"]


def run(slots: list[datetime], feeds: list[str], fetcher: Fetcher, store: Store,
        time_left_s: Callable[[], float] | None = None,
        min_time_s: float = 60.0) -> dict:
    """Proses semua kombinasi slot dan feed. Berhenti lebih awal kalau waktu Lambda hampir habis."""
    summary = {"ok": 0, "skipped": 0, "missing": 0, "error": 0, "not_attempted": 0}
    jobs = [(feed, slot) for slot in slots for feed in feeds]
    for i, (feed, slot) in enumerate(jobs):
        if time_left_s is not None and time_left_s() < min_time_s:
            summary["not_attempted"] = len(jobs) - i
            break
        summary[process_slot(feed, slot, fetcher, store)] += 1
    return summary
