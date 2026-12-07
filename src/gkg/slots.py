"""Slot 15 menit, nama file GDELT, dan kunci S3."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

SLOT = timedelta(minutes=15)
BASE_URL = "https://data.gdeltproject.org/gdeltv2"
FEEDS = {
    "eng": "{ts}.gkg.csv.zip",
    "translation": "{ts}.translation.gkg.csv.zip",
}


def slot_ts(slot: datetime) -> str:
    return slot.strftime("%Y%m%d%H%M%S")


def floor_slot(dt: datetime) -> datetime:
    dt = dt.astimezone(timezone.utc).replace(second=0, microsecond=0)
    return dt - timedelta(minutes=dt.minute % 15)


def recent_slots(now: datetime, n: int, lag: timedelta = SLOT) -> list[datetime]:
    """n slot terakhir yang seharusnya sudah terbit, dari yang terbaru."""
    newest = floor_slot(now - lag)
    return [newest - i * SLOT for i in range(n)]


def file_url(feed: str, slot: datetime) -> str:
    return f"{BASE_URL}/{FEEDS[feed].format(ts=slot_ts(slot))}"


def _partition(feed: str, slot: datetime) -> str:
    return f"feed={feed}/date={slot:%Y-%m-%d}"


def matches_key(feed: str, slot: datetime) -> str:
    return f"raw/gkg_matches/{_partition(feed, slot)}/{slot_ts(slot)}.jsonl"


def stats_key(feed: str, slot: datetime) -> str:
    return f"raw/gkg_stats/{_partition(feed, slot)}/{slot_ts(slot)}.json"


def matches_prefix(feed: str, day: date) -> str:
    return f"raw/gkg_matches/feed={feed}/date={day:%Y-%m-%d}/"


def stats_prefix(feed: str, day: date) -> str:
    return f"raw/gkg_stats/feed={feed}/date={day:%Y-%m-%d}/"


def curated_key(day: date) -> str:
    return f"curated/gkg_matches/date={day:%Y-%m-%d}/part.parquet"


def curated_stats_key(day: date) -> str:
    return f"curated/gkg_transform_stats/date={day:%Y-%m-%d}/stats.json"
