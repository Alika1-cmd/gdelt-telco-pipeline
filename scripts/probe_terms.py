"""Hitung kemunculan istilah di data GKG yang sudah ada di local_cache/.

Pakai: python scripts/probe_terms.py
Tidak mengunduh apa pun. Hanya membaca file zip di local_cache/.
Hitungan dalam URL unik. Kolom "judul/URL" memeriksa judul dan URL,
kolom "organisasi" memeriksa nama organisasi hasil ekstraksi GDELT.
"""
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from gkg.ingest import _read_zip_lines  # noqa: E402
from gkg.parser import (  # noqa: E402
    COL_EXTRAS,
    COL_SOURCE,
    COL_URL,
    N_FIELDS,
    normalize,
    parse_title,
)

COL_ORGS_V1 = 13
COL_ORGS_V2 = 14
CACHE = Path(__file__).resolve().parent.parent / "local_cache"

TERMS = {
    # perusahaan dan variannya
    "telkomsel": r"\btelkomsel\b",
    "telkom (semua)": r"\btelkom\b",
    "indihome": r"\bindihome\b",
    "indosat": r"\bindosat\b",
    "ooredoo": r"\booredoo\b",
    "hutchison": r"\bhutchison\b",
    "tri indonesia": r"\b(tri indonesia|3 indonesia)\b",
    "xl axiata": r"\bxl axiata\b",
    "xlsmart": r"\bxlsmart\b",
    "xl smart": r"\bxl smart\b",
    "smartfren": r"\bsmartfren\b",
    "xl (kata lepas)": r"\bxl\b",
    "axiata": r"\baxiata\b",
    # topik sektor
    "komdigi": r"\bkomdigi\b",
    "kominfo": r"\bkominfo\b",
    "operator seluler/telko": r"\boperator (seluler|telekomunikasi|telko)\b",
    "telekomunikasi": r"\btelekomunikasi\b",
    "5g": r"\b5g\b",
    "starlink": r"\bstarlink\b",
}
COMPILED = {k: re.compile(v) for k, v in TERMS.items()}


def org_names(fields):
    names = []
    for col in (COL_ORGS_V1, COL_ORGS_V2):
        for item in fields[col].split(";"):
            name = item.rsplit(",", 1)[0].strip()
            if name:
                names.append(name)
    return names


def main():
    files = sorted(CACHE.glob("*.zip"))
    if not files:
        print("local_cache/ kosong. Jalankan compare_filters.py dulu.")
        return

    all_urls = set()
    id_urls = set()
    feed_urls = defaultdict(set)
    text_hits = defaultdict(dict)  # istilah -> {url: judul}
    org_hits = defaultdict(set)

    for path in files:
        feed = path.name.split("_", 1)[0]
        for line in _read_zip_lines(path.read_bytes()):
            fields = line.rstrip("\r\n").split("\t")
            if len(fields) != N_FIELDS:
                continue
            url = fields[COL_URL]
            title = parse_title(fields[COL_EXTRAS])
            all_urls.add(url)
            feed_urls[feed].add(url)
            if fields[COL_SOURCE].endswith(".id"):
                id_urls.add(url)
            text = normalize(f"{url} {title or ''}")
            org_text = normalize(" ; ".join(org_names(fields)))
            for term, pattern in COMPILED.items():
                if pattern.search(text):
                    text_hits[term].setdefault(url, title)
                if pattern.search(org_text):
                    org_hits[term].add(url)

    print(f"File dibaca: {len(files)}")
    print(f"URL unik: {len(all_urls)}")
    for feed, urls in sorted(feed_urls.items()):
        print(f"  aliran {feed}: {len(urls)}")
    print(f"URL unik dengan domain sumber .id: {len(id_urls)}")

    print("\nistilah                  judul/URL  organisasi")
    for term in TERMS:
        print(f"{term:<24} {len(text_hits[term]):>9}  {len(org_hits[term]):>10}")

    print("\nContoh judul per istilah (maks 3):")
    for term in TERMS:
        hits = text_hits[term]
        if not hits:
            continue
        print(f"[{term}] {len(hits)} URL")
        for url, title in list(hits.items())[:3]:
            print(f"   {title} | {url}")


if __name__ == "__main__":
    main()
