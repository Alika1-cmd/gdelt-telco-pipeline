"""Kirim pesan backfill ke antrean SQS lewat AWS CLI.

Pakai, dari folder utama proyek:
  python scripts/enqueue_backfill.py --start 2026-11-08 --end 2026-12-07
  python scripts/enqueue_backfill.py --start 2026-11-08 --end 2026-12-07 \
      --queue-url URL --send

Tanpa --send, skrip hanya menampilkan rencana dan tidak mengirim apa pun.
Skrip memakai AWS CLI, bukan boto3, supaya kredensial dari `aws login` ikut terbaca.
Satu pesan berisi 24 slot (6 jam). Slot yang belum terbit dibuang.
"""
import argparse
import json
import shutil
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from gkg.slots import SLOT, floor_slot, slot_ts  # noqa: E402

SLOTS_PER_DAY = 96
DEFAULT_CHUNK = 24
LAG = timedelta(minutes=30)
BATCH_LIMIT = 10  # batas SendMessageBatch
LARGE_RUN = 500


def day_slots(day):
    start = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
    return [start + i * SLOT for i in range(SLOTS_PER_DAY)]


def build_messages(start, end, now, chunk=DEFAULT_CHUNK):
    """Daftar body pesan dari tanggal start sampai end (keduanya ikut).

    Slot yang lebih baru dari now dikurangi 30 menit dibuang karena filenya
    belum tentu terbit.
    """
    if chunk < 1:
        raise ValueError("chunk harus minimal 1")
    newest = floor_slot(now - LAG)
    messages = []
    day = start
    while day <= end:
        slots = [s for s in day_slots(day) if s <= newest]
        for i in range(0, len(slots), chunk):
            messages.append({"slots": [slot_ts(s) for s in slots[i:i + chunk]]})
        day += timedelta(days=1)
    return messages


def send_batches(queue_url, messages, run=subprocess.run, aws="aws",
                 tmp_dir="local_cache"):
    """Kirim pesan per 10 lewat `aws sqs send-message-batch`. Kembalikan jumlah terkirim."""
    Path(tmp_dir).mkdir(parents=True, exist_ok=True)
    tmp = Path(tmp_dir) / "_sqs_batch.json"
    sent = 0
    try:
        for i in range(0, len(messages), BATCH_LIMIT):
            group = messages[i:i + BATCH_LIMIT]
            entries = [{"Id": str(n), "MessageBody": json.dumps(m)}
                       for n, m in enumerate(group)]
            tmp.write_text(json.dumps(entries), encoding="utf-8")
            result = run(
                [aws, "sqs", "send-message-batch", "--queue-url", queue_url,
                 "--entries", f"file://{tmp.as_posix()}", "--output", "json"],
                capture_output=True, text=True,
            )
            if result.returncode != 0:
                raise RuntimeError(f"aws sqs gagal: {result.stderr.strip()}")
            failed = json.loads(result.stdout).get("Failed", [])
            if failed:
                raise RuntimeError(f"{len(failed)} pesan gagal dikirim: {failed}")
            sent += len(group)
    finally:
        tmp.unlink(missing_ok=True)
    return sent


def main(argv=None, now=None, run=subprocess.run):
    p = argparse.ArgumentParser(description="Kirim pesan backfill ke SQS.")
    p.add_argument("--start", required=True, type=date.fromisoformat,
                   help="tanggal awal UTC, YYYY-MM-DD")
    p.add_argument("--end", required=True, type=date.fromisoformat,
                   help="tanggal akhir UTC, ikut diproses")
    p.add_argument("--chunk-slots", type=int, default=DEFAULT_CHUNK)
    p.add_argument("--max-messages", type=int,
                   help="kirim hanya N pesan pertama, untuk uji coba")
    p.add_argument("--queue-url")
    p.add_argument("--send", action="store_true",
                   help="kirim sungguhan. Tanpa ini hanya rencana.")
    p.add_argument("--allow-large", action="store_true",
                   help=f"izinkan lebih dari {LARGE_RUN} pesan")
    args = p.parse_args(argv)

    if args.end < args.start:
        p.error("--end harus sama dengan atau setelah --start")
    now = now or datetime.now(timezone.utc)
    messages = build_messages(args.start, args.end, now, args.chunk_slots)
    if args.max_messages is not None:
        messages = messages[:args.max_messages]
    if not messages:
        p.error("tidak ada slot untuk dikirim")
    if len(messages) > LARGE_RUN and not args.allow_large:
        p.error(f"{len(messages)} pesan melebihi {LARGE_RUN}. Tambahkan --allow-large kalau memang disengaja.")

    n_slots = sum(len(m["slots"]) for m in messages)
    print(f"Pesan: {len(messages)}")
    print(f"Slot per feed: {n_slots}")
    print(f"Slot pertama: {messages[0]['slots'][0]}")
    print(f"Slot terakhir: {messages[-1]['slots'][-1]}")

    if not args.send:
        print("Hanya rencana. Tambahkan --send dan --queue-url untuk mengirim.")
        return 0
    if not args.queue_url:
        p.error("--send membutuhkan --queue-url")
    aws = shutil.which("aws") or "aws"
    sent = send_batches(args.queue_url, messages, run=run, aws=aws)
    print(f"Terkirim: {sent} pesan")
    return 0


if __name__ == "__main__":
    sys.exit(main())
