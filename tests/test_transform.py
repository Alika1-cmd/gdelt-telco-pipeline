import json
from datetime import date, datetime, timezone

import pyarrow.parquet as pq
import pytest

from gkg.adapters import LocalStore
from gkg.slots import (
    curated_key,
    curated_stats_key,
    matches_key,
    matches_prefix,
    stats_key,
    stats_prefix,
)
from gkg.transform import SCHEMA, dedup, read_rows, transform_day

DAY = date(2026, 12, 6)
FEEDS = ["eng", "translation"]


def slot(hour, minute):
    return datetime(2026, 12, 6, hour, minute, tzinfo=timezone.utc)


def row(url, company="telkom", seen="2026-12-06T11:30:00+00:00", title="Judul", tone=1.5,
        record_id="r1"):
    return {
        "record_id": record_id,
        "seen_at_utc": seen,
        "source": "example.com",
        "url": url,
        "title": title,
        "tone": tone,
        "company": company,
        "matched_in": "both",
    }


def put_matches(store, feed, s, rows):
    body = "".join(json.dumps(r) + "\n" for r in rows)
    store.put_bytes(matches_key(feed, s), body.encode("utf-8"), "application/x-ndjson")


def put_stats(store, feed, s, status):
    body = json.dumps({"feed": feed, "status": status}).encode("utf-8")
    store.put_bytes(stats_key(feed, s), body, "application/json")


def read_out(store):
    return pq.read_table(store.root / curated_key(DAY)).to_pylist()


def test_keys_are_consistent():
    s = slot(11, 30)
    assert matches_key("eng", s).startswith(matches_prefix("eng", DAY))
    assert stats_key("eng", s).startswith(stats_prefix("eng", DAY))


def test_merges_feeds_and_writes_parquet(tmp_path):
    store = LocalStore(tmp_path)
    put_matches(store, "eng", slot(11, 30), [row("https://a.com/1", record_id="e1")])
    put_matches(store, "translation", slot(11, 30), [row("https://b.com/2", company="indosat",
                                                          record_id="t1")])
    stats = transform_day(DAY, FEEDS, store)
    assert stats["status"] == "ok"
    assert stats["rows_written"] == 2
    assert stats["files_read"] == {"eng": 1, "translation": 1}
    table = pq.read_table(tmp_path / curated_key(DAY))
    assert table.schema.equals(SCHEMA)
    assert sorted(r["feed"] for r in table.to_pylist()) == ["eng", "translation"]


def test_same_article_in_both_feeds_keeps_earliest(tmp_path):
    store = LocalStore(tmp_path)
    put_matches(store, "eng", slot(11, 45),
                [row("https://a.com/1", seen="2026-12-06T11:45:00+00:00", record_id="e1")])
    put_matches(store, "translation", slot(11, 30),
                [row("https://a.com/1", seen="2026-12-06T11:30:00+00:00", record_id="t1")])
    stats = transform_day(DAY, FEEDS, store)
    assert stats["rows_read"] == 2
    assert stats["duplicates_dropped"] == 1
    out = read_out(store)
    assert len(out) == 1
    assert out[0]["feed"] == "translation"


def test_tie_goes_to_first_feed():
    a = {**row("https://a.com/1"), "feed": "translation", "seen_at_utc": datetime(2026, 12, 6, 11, 30, tzinfo=timezone.utc)}
    b = {**a, "feed": "eng"}
    kept, dropped = dedup([a, b], FEEDS)
    assert dropped == 1
    assert kept[0]["feed"] == "eng"


def test_same_url_different_company_both_kept(tmp_path):
    store = LocalStore(tmp_path)
    put_matches(store, "eng", slot(11, 30), [
        row("https://a.com/1", company="telkom"),
        row("https://a.com/1", company="indosat"),
    ])
    stats = transform_day(DAY, FEEDS, store)
    assert stats["rows_written"] == 2
    assert stats["duplicates_dropped"] == 0


def test_bad_lines_are_counted_and_skipped(tmp_path):
    store = LocalStore(tmp_path)
    good = json.dumps(row("https://a.com/1"))
    body = good + "\n" + "bukan json\n" + json.dumps({"url": "x"}) + "\n"
    store.put_bytes(matches_key("eng", slot(11, 30)), body.encode("utf-8"), "x")
    stats = transform_day(DAY, FEEDS, store)
    assert stats["rows_bad"] == 2
    assert stats["rows_written"] == 1


def test_raw_u2028_in_title_is_one_valid_row(tmp_path):
    # ingest menulis JSONL dengan ensure_ascii=False, jadi U+2028 di judul tersimpan
    # mentah. splitlines() dulu memotong objek ini menjadi dua potongan rusak.
    store = LocalStore(tmp_path)
    title = "Telkomsel\rrilis paket baru"
    body = json.dumps(row("https://a.com/z", title=title), ensure_ascii=False) + "\n"
    assert " " in body  # memastikan karakternya mentah, bukan escape \\u2028
    store.put_bytes(matches_key("eng", slot(11, 30)), body.encode("utf-8"), "x")
    rows, info = read_rows(DAY, FEEDS, store)
    assert info["rows_bad"] == 0
    assert len(rows) == 1 and rows[0]["title"] == title


def test_null_title_and_tone_survive(tmp_path):
    store = LocalStore(tmp_path)
    put_matches(store, "eng", slot(11, 30), [row("https://a.com/1", title=None, tone=None)])
    transform_day(DAY, FEEDS, store)
    out = read_out(store)[0]
    assert out["title"] is None
    assert out["tone"] is None


def test_day_with_empty_files_writes_empty_parquet(tmp_path):
    store = LocalStore(tmp_path)
    put_matches(store, "eng", slot(11, 30), [])
    stats = transform_day(DAY, FEEDS, store)
    assert stats["status"] == "ok"
    assert stats["rows_written"] == 0
    table = pq.read_table(tmp_path / curated_key(DAY))
    assert table.num_rows == 0
    assert table.schema.equals(SCHEMA)


def test_no_input_writes_nothing(tmp_path):
    store = LocalStore(tmp_path)
    stats = transform_day(DAY, FEEDS, store)
    assert stats["status"] == "no_input"
    assert not (tmp_path / curated_key(DAY)).exists()
    assert not (tmp_path / curated_stats_key(DAY)).exists()


def test_coverage_counts_statuses(tmp_path):
    store = LocalStore(tmp_path)
    put_matches(store, "eng", slot(11, 30), [row("https://a.com/1")])
    put_stats(store, "eng", slot(11, 30), "ok")
    put_stats(store, "eng", slot(11, 45), "ok")
    put_stats(store, "translation", slot(11, 30), "missing")
    put_stats(store, "translation", slot(11, 45), "error")
    cov = transform_day(DAY, FEEDS, store)["coverage"]
    assert cov["eng"] == {"ok": 2, "missing": 0, "error": 0, "absent": 94}
    assert cov["translation"] == {"ok": 0, "missing": 1, "error": 1, "absent": 94}


def test_rerun_is_idempotent(tmp_path):
    store = LocalStore(tmp_path)
    put_matches(store, "eng", slot(11, 30), [row("https://a.com/1")])
    transform_day(DAY, FEEDS, store)
    first = read_out(store)
    keys_before = store.list_keys("curated/")
    transform_day(DAY, FEEDS, store)
    assert read_out(store) == first
    assert store.list_keys("curated/") == keys_before


def test_stats_file_matches_return_value(tmp_path):
    store = LocalStore(tmp_path)
    put_matches(store, "eng", slot(11, 30), [row("https://a.com/1")])
    stats = transform_day(DAY, FEEDS, store)
    assert store.get_json(curated_stats_key(DAY)) == stats


# ---------- handler (tanpa AWS) ----------

def test_handler_with_date_event(tmp_path, monkeypatch):
    import gkg.handler_transform as h

    store = LocalStore(tmp_path)
    put_matches(store, "eng", slot(11, 30), [row("https://a.com/1")])
    monkeypatch.setenv("BUCKET", "dummy")
    monkeypatch.setattr(h, "S3Store", lambda bucket: store)
    results = h.handler({"date": "2026-12-06"}, None)
    assert results[0]["rows_written"] == 1


def test_handler_default_is_yesterday(tmp_path, monkeypatch):
    import gkg.handler_transform as h

    captured = {}

    def fake_transform_day(day, feeds, store):
        captured["day"] = day
        return {"date": day.isoformat(), "status": "ok"}

    monkeypatch.setenv("BUCKET", "dummy")
    monkeypatch.setattr(h, "S3Store", lambda bucket: LocalStore(tmp_path))
    monkeypatch.setattr(h, "transform_day", fake_transform_day)
    h.handler({}, None)
    today = datetime.now(timezone.utc).date()
    assert (today - captured["day"]).days == 1


def test_handler_raises_on_no_input(tmp_path, monkeypatch):
    import gkg.handler_transform as h

    monkeypatch.setenv("BUCKET", "dummy")
    monkeypatch.setattr(h, "S3Store", lambda bucket: LocalStore(tmp_path))
    with pytest.raises(RuntimeError):
        h.handler({"date": "2026-12-06"}, None)


def test_handler_rejects_unknown_feed(tmp_path, monkeypatch):
    import gkg.handler_transform as h

    monkeypatch.setenv("BUCKET", "dummy")
    monkeypatch.setenv("FEEDS", "eng,xyz")
    monkeypatch.setattr(h, "S3Store", lambda bucket: LocalStore(tmp_path))
    with pytest.raises(ValueError):
        h.handler({"date": "2026-12-06"}, None)


# ---------- S3Store dengan klien palsu (tanpa AWS) ----------

class FakeS3Client:
    class exceptions:
        class NoSuchKey(Exception):
            pass

    def __init__(self, pages, objects):
        self.pages = pages
        self.objects = objects

    def get_paginator(self, name):
        assert name == "list_objects_v2"
        outer = self

        class P:
            def paginate(self, Bucket, Prefix):
                return iter(outer.pages)

        return P()

    def get_object(self, Bucket, Key):
        if Key not in self.objects:
            raise self.exceptions.NoSuchKey()
        import io
        return {"Body": io.BytesIO(self.objects[Key])}


def test_s3store_list_keys_spans_pages_and_get_bytes():
    pytest.importorskip("boto3")  # boto3 ada di runtime Lambda, di laptop mungkin belum
    from gkg.adapters import S3Store

    client = FakeS3Client(
        pages=[{"Contents": [{"Key": "b"}, {"Key": "a"}]}, {}, {"Contents": [{"Key": "c"}]}],
        objects={"a": b"isi"},
    )
    store = S3Store("bucket", client=client)
    assert store.list_keys("p/") == ["a", "b", "c"]
    assert store.get_bytes("a") == b"isi"
    assert store.get_bytes("tidak-ada") is None
