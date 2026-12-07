import io
import json
import zipfile
from datetime import datetime, timezone

from gkg.adapters import LocalStore
from gkg.ingest import process_slot, run
from gkg.slots import file_url, matches_key, recent_slots, stats_key

SLOT = datetime(2026, 12, 6, 11, 30, tzinfo=timezone.utc)


def make_line(url, title, tone="1.0,1,1"):
    f = [""] * 27
    f[0] = "20261206113000-1"
    f[1] = "20261206113000"
    f[3] = "example.com"
    f[4] = url
    f[15] = tone
    f[26] = f"<PAGE_TITLE>{title}</PAGE_TITLE>"
    return "\t".join(f)


def make_zip(lines):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("x.csv", "\n".join(lines) + "\n")
    return buf.getvalue()


SAMPLE_ZIP = make_zip([
    make_line("https://a.com/5g-telkomsel", "5G Telkomsel"),
    make_line("https://a.com/b", "Berita lain"),
    make_line("https://a.com/c", "Indosat rilis paket"),
])


class FakeFetcher:
    def __init__(self, data):
        self.data = data  # bytes, None (404), atau Exception
        self.calls = []

    def fetch(self, url):
        self.calls.append(url)
        if isinstance(self.data, Exception):
            raise self.data
        return self.data


# ---------- slot dan kunci ----------

def test_recent_slots_newest_first_with_lag():
    now = datetime(2026, 12, 6, 12, 7, tzinfo=timezone.utc)
    slots = recent_slots(now, 3)
    assert [s.strftime("%H:%M") for s in slots] == ["11:45", "11:30", "11:15"]


def test_file_urls():
    assert file_url("eng", SLOT).endswith("/gdeltv2/20261206113000.gkg.csv.zip")
    assert file_url("translation", SLOT).endswith("/20261206113000.translation.gkg.csv.zip")


def test_keys_are_partitioned():
    assert matches_key("eng", SLOT) == "raw/gkg_matches/feed=eng/date=2026-12-06/20261206113000.jsonl"
    assert stats_key("translation", SLOT) == "raw/gkg_stats/feed=translation/date=2026-12-06/20261206113000.json"


# ---------- process_slot ----------

def test_ok_writes_matches_and_stats(tmp_path):
    store = LocalStore(tmp_path)
    assert process_slot("eng", SLOT, FakeFetcher(SAMPLE_ZIP), store) == "ok"
    stats = store.get_json(stats_key("eng", SLOT))
    assert stats["status"] == "ok"
    assert stats["rows_scanned"] == 3 and stats["rows_matched"] == 2
    rows = (tmp_path / matches_key("eng", SLOT)).read_text(encoding="utf-8").splitlines()
    assert sorted(json.loads(r)["company"] for r in rows) == ["indosat", "telkom"]


def test_ok_slot_is_skipped_on_rerun(tmp_path):
    store = LocalStore(tmp_path)
    process_slot("eng", SLOT, FakeFetcher(SAMPLE_ZIP), store)
    fetcher = FakeFetcher(SAMPLE_ZIP)
    assert process_slot("eng", SLOT, fetcher, store) == "skipped"
    assert fetcher.calls == []


def test_stats_record_filter_version(tmp_path):
    from gkg.parser import FILTER_VERSION
    store = LocalStore(tmp_path)
    process_slot("eng", SLOT, FakeFetcher(SAMPLE_ZIP), store)
    assert store.get_json(stats_key("eng", SLOT))["filter_version"] == FILTER_VERSION


def test_slot_with_old_filter_version_is_reprocessed(tmp_path):
    from gkg.parser import FILTER_VERSION
    store = LocalStore(tmp_path)
    process_slot("eng", SLOT, FakeFetcher(SAMPLE_ZIP), store)
    key = stats_key("eng", SLOT)
    stats = store.get_json(key)
    stats["filter_version"] = FILTER_VERSION - 1
    store.put_bytes(key, json.dumps(stats).encode("utf-8"), "application/json")
    fetcher = FakeFetcher(SAMPLE_ZIP)
    assert process_slot("eng", SLOT, fetcher, store) == "ok"
    assert len(fetcher.calls) == 1
    assert store.get_json(key)["filter_version"] == FILTER_VERSION


def test_stats_without_filter_version_are_reprocessed(tmp_path):
    store = LocalStore(tmp_path)
    key = stats_key("eng", SLOT)
    store.put_bytes(key, json.dumps({"status": "ok"}).encode("utf-8"), "application/json")
    assert process_slot("eng", SLOT, FakeFetcher(SAMPLE_ZIP), store) == "ok"


def test_missing_then_retried(tmp_path):
    store = LocalStore(tmp_path)
    assert process_slot("eng", SLOT, FakeFetcher(None), store) == "missing"
    assert store.get_json(stats_key("eng", SLOT))["status"] == "missing"
    assert process_slot("eng", SLOT, FakeFetcher(SAMPLE_ZIP), store) == "ok"


def test_bad_zip_is_error_not_crash(tmp_path):
    store = LocalStore(tmp_path)
    assert process_slot("eng", SLOT, FakeFetcher(b"bukan zip"), store) == "error"
    assert "BadZipFile" in store.get_json(stats_key("eng", SLOT))["error"]


def test_empty_result_still_writes_empty_file(tmp_path):
    store = LocalStore(tmp_path)
    data = make_zip([make_line("https://a.com/b", "Berita lain")])
    assert process_slot("eng", SLOT, FakeFetcher(data), store) == "ok"
    assert (tmp_path / matches_key("eng", SLOT)).read_bytes() == b""


def test_matches_identical_across_runs(tmp_path):
    a, b = LocalStore(tmp_path / "a"), LocalStore(tmp_path / "b")
    process_slot("eng", SLOT, FakeFetcher(SAMPLE_ZIP), a)
    process_slot("eng", SLOT, FakeFetcher(SAMPLE_ZIP), b)
    key = matches_key("eng", SLOT)
    assert (tmp_path / "a" / key).read_bytes() == (tmp_path / "b" / key).read_bytes()


# ---------- run ----------

def test_run_counts_statuses(tmp_path):
    summary = run([SLOT], ["eng", "translation"], FakeFetcher(SAMPLE_ZIP), LocalStore(tmp_path))
    assert summary["ok"] == 2 and summary["error"] == 0


def test_run_continues_after_error(tmp_path):
    summary = run([SLOT], ["eng", "translation"], FakeFetcher(OSError("putus")), LocalStore(tmp_path))
    assert summary["error"] == 2


def test_run_stops_when_time_is_low(tmp_path):
    left = iter([300, 30])
    summary = run([SLOT], ["eng", "translation"], FakeFetcher(SAMPLE_ZIP), LocalStore(tmp_path),
                  time_left_s=lambda: next(left))
    assert summary["ok"] == 1 and summary["not_attempted"] == 1


# ---------- handler (tanpa AWS) ----------

class FakeContext:
    def get_remaining_time_in_millis(self):
        return 600_000


def test_handler_backfill_event(tmp_path, monkeypatch):
    import gkg.handler as h

    monkeypatch.setenv("BUCKET", "dummy")
    monkeypatch.setenv("FEEDS", "eng")
    monkeypatch.setattr(h, "S3Store", lambda bucket: LocalStore(tmp_path))
    monkeypatch.setattr(h, "HttpFetcher", lambda: FakeFetcher(SAMPLE_ZIP))
    summary = h.handler({"slots": ["20261206113000", "20261206114500"]}, FakeContext())
    assert summary["ok"] == 2


def test_handler_raises_when_a_slot_fails(tmp_path, monkeypatch):
    import pytest
    import gkg.handler as h

    monkeypatch.setenv("BUCKET", "dummy")
    monkeypatch.setenv("FEEDS", "eng")
    monkeypatch.setattr(h, "S3Store", lambda bucket: LocalStore(tmp_path))
    monkeypatch.setattr(h, "HttpFetcher", lambda: FakeFetcher(OSError("putus")))
    with pytest.raises(RuntimeError):
        h.handler({"slots": ["20261206113000"]}, FakeContext())


def _sqs_event(*slot_lists):
    return {"Records": [{"body": json.dumps({"slots": slots})} for slots in slot_lists]}


def _patch_handler(h, monkeypatch, tmp_path, fetcher):
    monkeypatch.setenv("BUCKET", "dummy")
    monkeypatch.setenv("FEEDS", "eng")
    monkeypatch.setattr(h, "S3Store", lambda bucket: LocalStore(tmp_path))
    monkeypatch.setattr(h, "HttpFetcher", lambda: fetcher)


def test_handler_sqs_event_processes_all_records(tmp_path, monkeypatch):
    import gkg.handler as h

    _patch_handler(h, monkeypatch, tmp_path, FakeFetcher(SAMPLE_ZIP))
    event = _sqs_event(["20261206113000"], ["20261206114500", "20261206120000"])
    assert h.handler(event, FakeContext())["ok"] == 3


def test_handler_sqs_fails_when_slots_not_attempted(tmp_path, monkeypatch):
    import pytest
    import gkg.handler as h

    class LowTime:
        def get_remaining_time_in_millis(self):
            return 10_000

    _patch_handler(h, monkeypatch, tmp_path, FakeFetcher(SAMPLE_ZIP))
    with pytest.raises(RuntimeError, match="belum dicoba"):
        h.handler(_sqs_event(["20261206113000"]), LowTime())


def test_handler_manual_event_does_not_raise_when_not_attempted(tmp_path, monkeypatch):
    import gkg.handler as h

    class LowTime:
        def get_remaining_time_in_millis(self):
            return 10_000

    _patch_handler(h, monkeypatch, tmp_path, FakeFetcher(SAMPLE_ZIP))
    summary = h.handler({"slots": ["20261206113000"]}, LowTime())
    assert summary["not_attempted"] == 1


def test_handler_sqs_missing_slot_does_not_fail(tmp_path, monkeypatch):
    import gkg.handler as h

    _patch_handler(h, monkeypatch, tmp_path, FakeFetcher(None))
    summary = h.handler(_sqs_event(["20261206113000"]), FakeContext())
    assert summary["missing"] == 1


def test_handler_scheduler_event_uses_recent_slots(tmp_path, monkeypatch):
    import gkg.handler as h

    monkeypatch.setenv("LOOKBACK_SLOTS", "2")
    _patch_handler(h, monkeypatch, tmp_path, FakeFetcher(SAMPLE_ZIP))
    assert h.handler({}, FakeContext())["ok"] == 2
