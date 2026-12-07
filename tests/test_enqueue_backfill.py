import importlib.util
import json
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

_spec = importlib.util.spec_from_file_location(
    "enqueue_backfill",
    Path(__file__).resolve().parent.parent / "scripts" / "enqueue_backfill.py",
)
eb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(eb)

NOW = datetime(2026, 12, 8, 0, 0, tzinfo=timezone.utc)


def test_full_day_is_four_messages_of_24_slots():
    msgs = eb.build_messages(date(2026, 11, 10), date(2026, 11, 10), NOW)
    assert len(msgs) == 4
    assert all(len(m["slots"]) == 24 for m in msgs)
    assert msgs[0]["slots"][0] == "20261110000000"
    assert msgs[-1]["slots"][-1] == "20261110234500"


def test_three_days_are_twelve_messages():
    assert len(eb.build_messages(date(2026, 11, 10), date(2026, 11, 12), NOW)) == 12


def test_unpublished_slots_are_dropped():
    now = datetime(2026, 12, 7, 8, 10, tzinfo=timezone.utc)
    msgs = eb.build_messages(date(2026, 12, 7), date(2026, 12, 7), now)
    slots = [s for m in msgs for s in m["slots"]]
    assert slots[-1] == "20261207073000"
    assert len(slots) == 31
    assert [len(m["slots"]) for m in msgs] == [24, 7]


def test_days_after_now_give_no_messages():
    assert eb.build_messages(date(2026, 12, 9), date(2026, 12, 9), NOW) == []


def test_custom_chunk_size():
    msgs = eb.build_messages(date(2026, 11, 10), date(2026, 11, 10), NOW, chunk=40)
    assert [len(m["slots"]) for m in msgs] == [40, 40, 16]


def test_chunk_must_be_positive():
    with pytest.raises(ValueError):
        eb.build_messages(date(2026, 11, 10), date(2026, 11, 10), NOW, chunk=0)


class FakeRun:
    def __init__(self, stdout='{"Successful": [], "Failed": []}', returncode=0, stderr=""):
        self.calls = []
        self.result = SimpleNamespace(stdout=stdout, returncode=returncode, stderr=stderr)

    def __call__(self, cmd, **kwargs):
        path = cmd[cmd.index("--entries") + 1].removeprefix("file://")
        self.calls.append(json.loads(Path(path).read_text(encoding="utf-8")))
        return self.result


def test_send_batches_groups_by_ten(tmp_path):
    msgs = [{"slots": [str(i)]} for i in range(25)]
    run = FakeRun()
    assert eb.send_batches("url", msgs, run=run, tmp_dir=tmp_path) == 25
    assert [len(c) for c in run.calls] == [10, 10, 5]
    assert json.loads(run.calls[0][0]["MessageBody"]) == {"slots": ["0"]}
    assert not (tmp_path / "_sqs_batch.json").exists()


def test_send_batches_raises_on_failed_entries(tmp_path):
    run = FakeRun(stdout='{"Failed": [{"Id": "0"}]}')
    with pytest.raises(RuntimeError, match="gagal dikirim"):
        eb.send_batches("url", [{"slots": ["1"]}], run=run, tmp_dir=tmp_path)


def test_send_batches_raises_on_cli_error(tmp_path):
    run = FakeRun(returncode=255, stderr="AccessDenied")
    with pytest.raises(RuntimeError, match="AccessDenied"):
        eb.send_batches("url", [{"slots": ["1"]}], run=run, tmp_dir=tmp_path)


def test_main_without_send_does_not_call_aws(capsys):
    def boom(*a, **k):
        raise AssertionError("tidak boleh memanggil aws")

    code = eb.main(["--start", "2026-11-10", "--end", "2026-11-10"], now=NOW, run=boom)
    out = capsys.readouterr().out
    assert code == 0
    assert "Pesan: 4" in out and "Hanya rencana" in out


def test_main_send_requires_queue_url():
    with pytest.raises(SystemExit):
        eb.main(["--start", "2026-11-10", "--end", "2026-11-10", "--send"], now=NOW)


def test_main_refuses_large_runs_without_flag():
    with pytest.raises(SystemExit):
        eb.main(["--start", "2026-01-01", "--end", "2026-12-01"], now=NOW)


def test_main_rejects_reversed_dates():
    with pytest.raises(SystemExit):
        eb.main(["--start", "2026-11-12", "--end", "2026-11-10"], now=NOW)


def test_main_max_messages_limits_send(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    run = FakeRun()
    eb.main(["--start", "2026-11-10", "--end", "2026-11-12", "--max-messages", "1",
             "--queue-url", "url", "--send"], now=NOW, run=run)
    assert [len(c) for c in run.calls] == [1]
