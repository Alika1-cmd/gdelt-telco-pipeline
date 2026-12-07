"""Bandingkan filter judul/URL dengan filter kolom organisasi pada data GKG satu hari.

Pakai: python scripts/compare_filters.py [YYYY-MM-DD] [jumlah_slot]
Default: 2026-12-04 dan 67 slot (00:00 sampai 16:30 UTC).
File diunduh ke local_cache/ dan dipakai ulang pada putaran berikutnya.
Hanya membaca dan menghitung. Tidak menulis ke AWS atau local_s3/.
"""
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from gkg.adapters import HttpFetcher  # noqa: E402
from gkg.ingest import _read_zip_lines  # noqa: E402
from gkg.parser import (  # noqa: E402
    COL_EXTRAS,
    COL_SOURCE,
    COL_URL,
    COMPANY_PATTERNS,
    N_FIELDS,
    _hits,
    match_companies,
    parse_title,
)
from gkg.slots import FEEDS, SLOT, file_url, slot_ts  # noqa: E402

COL_ORGS_V1 = 13  # V1Organizations
COL_ORGS_V2 = 14  # V2EnhancedOrganizations
MAX_EXTRA_PER_COMPANY = 40

CACHE = Path(__file__).resolve().parent.parent / "local_cache"


def org_names(fields):
    names = []
    for col in (COL_ORGS_V1, COL_ORGS_V2):
        for item in fields[col].split(";"):
            name = item.rsplit(",", 1)[0].strip()
            if name:
                names.append(name)
    return names


def download(job):
    feed, slot = job
    path = CACHE / f"{feed}_{slot_ts(slot)}.zip"
    if path.exists():
        return path
    data = HttpFetcher().fetch(file_url(feed, slot))
    if data is None:
        return None
    path.write_bytes(data)
    return path


def main():
    day = sys.argv[1] if len(sys.argv) > 1 else "2026-12-04"
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 67
    start = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    jobs = [(feed, start + i * SLOT) for i in range(n) for feed in FEEDS]
    CACHE.mkdir(exist_ok=True)

    print(f"Mengunduh {len(jobs)} file (4 sekaligus). Ini bisa makan beberapa menit.")
    with ThreadPoolExecutor(max_workers=4) as pool:
        paths = list(pool.map(download, jobs))

    by_title = defaultdict(set)  # perusahaan -> set URL (filter sekarang)
    by_orgs = defaultdict(set)   # perusahaan -> set URL (kolom organisasi)
    detail = {}                  # (perusahaan, url) -> (feed, sumber, judul, nama organisasi)
    samples = []
    scanned = 0
    missing = 0
    for (feed, slot), path in zip(jobs, paths):
        if path is None:
            missing += 1
            continue
        for line in _read_zip_lines(path.read_bytes()):
            fields = line.rstrip("\r\n").split("\t")
            if len(fields) != N_FIELDS:
                continue
            scanned += 1
            url = fields[COL_URL]
            title = parse_title(fields[COL_EXTRAS])
            for company in match_companies(url, title):
                by_title[company].add(url)
            names = org_names(fields)
            for company in _hits(" ; ".join(names)):
                by_orgs[company].add(url)
                if (company, url) not in detail:
                    matched = [x for x in names if company in _hits(x)]
                    detail[(company, url)] = (feed, fields[COL_SOURCE], title, "; ".join(sorted(set(matched)))[:80])
                    if len(samples) < 3:
                        samples.append(fields[COL_ORGS_V2][:150])

    print(f"\nFile hilang (404): {missing} dari {len(jobs)}")
    print(f"Baris dipindai: {scanned}")
    print("\nperusahaan  judul/URL  organisasi  irisan  hanya_organisasi  hanya_judul_url")
    for company in COMPANY_PATTERNS:
        a, b = by_title[company], by_orgs[company]
        print(f"{company:<10}  {len(a):>9}  {len(b):>10}  {len(a & b):>6}  {len(b - a):>16}  {len(a - b):>14}")

    print("\nContoh isi kolom organisasi (untuk memastikan kolomnya benar):")
    for s in samples:
        print("  ", s)

    for company in COMPANY_PATTERNS:
        extra = sorted(by_orgs[company] - by_title[company])
        print(f"\n[{company}] hanya terdeteksi lewat organisasi: {len(extra)} URL (maks {MAX_EXTRA_PER_COMPANY} ditampilkan)")
        for url in extra[:MAX_EXTRA_PER_COMPANY]:
            feed, source, title, matched = detail[(company, url)]
            print(f"  {feed:<11} {source} | {title} | org: {matched}\n      {url}")


if __name__ == "__main__":
    main()
