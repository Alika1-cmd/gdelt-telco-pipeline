"""Transform harian: gabungkan JSONL per slot menjadi satu file Parquet per tanggal.

Tidak ada import AWS di sini. Store dioper dari luar, jadi tes bisa memakai
LocalStore. Hanya pyarrow yang dibutuhkan (di Lambda lewat layer).

Aturan utama:
- Baris unik per (url, company). Kalau artikel yang sama muncul di aliran
  Inggris dan translation, yang dipertahankan adalah yang paling awal dilihat.
  Seri waktu dimenangkan feed yang lebih dulu di daftar feeds.
- Menjalankan ulang untuk tanggal yang sama menimpa file yang sama (idempoten).
- Tanggal tanpa satu pun file mentah berstatus no_input dan tidak menulis apa pun.
"""
from __future__ import annotations

import io
import json
from datetime import date, datetime, timezone
from typing import Protocol

import pyarrow as pa
import pyarrow.parquet as pq

from gkg.slots import curated_key, curated_stats_key, matches_prefix, stats_prefix

SLOTS_PER_DAY = 96

SCHEMA = pa.schema([
    ("record_id", pa.string()),
    ("seen_at_utc", pa.timestamp("us", tz="UTC")),
    ("source", pa.string()),
    ("url", pa.string()),
    ("title", pa.string()),
    ("tone", pa.float64()),
    ("company", pa.string()),
    ("matched_in", pa.string()),
    ("feed", pa.string()),
])


class Store(Protocol):
    def list_keys(self, prefix: str) -> list[str]: ...
    def get_bytes(self, key: str) -> bytes | None: ...
    def get_json(self, key: str) -> dict | None: ...
    def put_bytes(self, key: str, data: bytes, content_type: str) -> None: ...


def _parse_row(line: str, feed: str) -> dict:
    """Ubah satu baris JSONL menjadi dict bertipe. Lempar ValueError kalau rusak."""
    try:
        raw = json.loads(line)
        seen = datetime.fromisoformat(raw["seen_at_utc"])
        if seen.tzinfo is None:
            seen = seen.replace(tzinfo=timezone.utc)
        tone = raw.get("tone")
        return {
            "record_id": raw["record_id"],
            "seen_at_utc": seen,
            "source": raw["source"],
            "url": raw["url"],
            "title": raw.get("title"),
            "tone": None if tone is None else float(tone),
            "company": raw["company"],
            "matched_in": raw["matched_in"],
            "feed": feed,
        }
    except (KeyError, TypeError, ValueError) as e:  # JSONDecodeError turunan ValueError
        raise ValueError(f"baris rusak: {e}") from e


def read_rows(day: date, feeds: list[str], store: Store) -> tuple[list[dict], dict]:
    """Baca semua JSONL tanggal itu. Kembalikan (baris, info)."""
    rows: list[dict] = []
    files_read = {feed: 0 for feed in feeds}
    rows_bad = 0
    for feed in feeds:
        for key in store.list_keys(matches_prefix(feed, day)):
            data = store.get_bytes(key)
            if data is None:
                continue
            files_read[feed] += 1
            # Dipotong hanya di "\n". splitlines() juga memotong di \r, U+2028, dan
            # pemisah Unicode lain yang bisa muncul mentah di judul (ensure_ascii=False).
            for line in data.decode("utf-8").split("\n"):
                if not line.strip():  # string kosong, termasuk sisa setelah "\n" terakhir
                    continue
                try:
                    rows.append(_parse_row(line, feed))
                except ValueError:
                    rows_bad += 1
    return rows, {"files_read": files_read, "rows_bad": rows_bad}


def dedup(rows: list[dict], feeds: list[str]) -> tuple[list[dict], int]:
    """Satu baris per (url, company). Pemenang: seen_at_utc paling awal, lalu urutan feed."""
    order = {feed: i for i, feed in enumerate(feeds)}
    ranked = sorted(rows, key=lambda r: (r["seen_at_utc"], order[r["feed"]], r["record_id"]))
    kept: dict[tuple[str, str], dict] = {}
    for r in ranked:
        kept.setdefault((r["url"], r["company"]), r)
    return list(kept.values()), len(rows) - len(kept)


def to_parquet_bytes(rows: list[dict]) -> bytes:
    columns = {name: [r[name] for r in rows] for name in SCHEMA.names}
    table = pa.Table.from_pydict(columns, schema=SCHEMA)
    buf = io.BytesIO()
    pq.write_table(table, buf, compression="snappy")
    return buf.getvalue()


def coverage(day: date, feeds: list[str], store: Store) -> dict:
    """Hitung status slot per feed dari file stats ingest. absent = belum pernah dicoba."""
    result = {}
    for feed in feeds:
        counts = {"ok": 0, "missing": 0, "error": 0}
        seen = 0
        for key in store.list_keys(stats_prefix(feed, day)):
            stats = store.get_json(key)
            if not stats:
                continue
            seen += 1
            status = stats.get("status")
            if status in counts:
                counts[status] += 1
        counts["absent"] = max(SLOTS_PER_DAY - seen, 0)
        result[feed] = counts
    return result


def transform_day(day: date, feeds: list[str], store: Store,
                  now: datetime | None = None) -> dict:
    """Proses satu tanggal. Kembalikan statistik dengan kunci status: ok atau no_input."""
    rows, info = read_rows(day, feeds, store)
    stats = {
        "date": day.isoformat(),
        "processed_at": (now or datetime.now(timezone.utc)).isoformat(),
        "files_read": info["files_read"],
        "rows_bad": info["rows_bad"],
        "coverage": coverage(day, feeds, store),
    }
    if sum(info["files_read"].values()) == 0:
        stats.update(status="no_input", rows_read=0, duplicates_dropped=0, rows_written=0)
        return stats

    unique, dropped = dedup(rows, feeds)
    # Parquet ditulis dulu, statistik terakhir. Sama seperti ingest.
    store.put_bytes(curated_key(day), to_parquet_bytes(unique), "application/octet-stream")
    stats.update(status="ok", rows_read=len(rows), duplicates_dropped=dropped,
                 rows_written=len(unique))
    store.put_bytes(curated_stats_key(day), json.dumps(stats).encode("utf-8"),
                    "application/json")
    return stats
