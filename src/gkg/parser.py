"""Parser dan filter untuk file GDELT GKG 2.1 (27 kolom, dipisah tab).

Modul ini sengaja tidak bergantung pada AWS supaya bisa diuji dengan pytest
di laptop. Lambda nanti cukup memanggil filter_lines().
"""
from __future__ import annotations

import html
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterable

N_FIELDS = 27
COL_RECORD_ID = 0   # kolom 1
COL_DATE = 1        # kolom 2, format YYYYMMDDHHMMSS
COL_SOURCE = 3      # kolom 4, nama sumber (biasanya domain)
COL_URL = 4         # kolom 5
COL_TONE = 15       # kolom 16, V2Tone, nilai pertama = tone
COL_EXTRAS = 26     # kolom 27, berisi <PAGE_TITLE>

# Naikkan angka ini setiap kali COMPANY_PATTERNS atau EXCLUDE_PATTERNS berubah.
# Slot yang statistiknya berversi lain akan diproses ulang oleh ingest.
FILTER_VERSION = 2

# Pola dicocokkan pada teks yang sudah dinormalisasi:
# huruf kecil, dan tanda - _ + . / diganti spasi.
COMPANY_PATTERNS = {
    "telkom": re.compile(r"\b(telkomsel|telkom|indihome)\b"),
    "indosat": re.compile(r"\bindosat\b"),
    "xlsmart": re.compile(r"\b(xlsmart|xl axiata|smartfren)\b"),
}

# "Telkom" juga nama operator di Kenya dan Afrika Selatan, dan nama universitas.
# "telkom foundation" ditambahkan setelah data 2026-12-04: telecompaper
# memberitakan yayasan milik Telkom Afrika Selatan dengan nama itu.
EXCLUDE_PATTERNS = {
    "telkom": re.compile(
        r"\btelkom (kenya|sa|south africa|university|foundation)\b"
        r"|\btelkom co (za|ke)\b"
    ),
}

_TITLE_RE = re.compile(r"<PAGE_TITLE>(.*?)</PAGE_TITLE>", re.DOTALL)
_NORMALIZE_RE = re.compile(r"[-_+./]+")


@dataclass(frozen=True)
class Match:
    record_id: str
    seen_at_utc: datetime
    source: str
    url: str
    title: str | None
    tone: float | None
    company: str
    matched_in: str  # "url", "title", atau "both"


@dataclass
class ScanStats:
    rows_scanned: int = 0
    rows_malformed: int = 0
    rows_matched: int = 0  # jumlah artikel, bukan pasangan artikel-perusahaan


def normalize(text: str) -> str:
    return _NORMALIZE_RE.sub(" ", text.lower())


def parse_title(extras: str) -> str | None:
    m = _TITLE_RE.search(extras or "")
    if not m:
        return None
    title = html.unescape(m.group(1)).strip()
    return title or None


def parse_tone(v2tone: str) -> float | None:
    first = (v2tone or "").split(",", 1)[0].strip()
    try:
        return float(first)
    except ValueError:
        return None


def parse_date(value: str) -> datetime:
    return datetime.strptime(value, "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)


def _hits(text: str) -> set[str]:
    norm = normalize(text)
    found = set()
    for company, pattern in COMPANY_PATTERNS.items():
        exclude = EXCLUDE_PATTERNS.get(company)
        # Buang dulu sebutan terlarang, lalu cek apakah masih ada sebutan sah.
        candidate = exclude.sub(" ", norm) if exclude else norm
        if pattern.search(candidate):
            found.add(company)
    return found


def match_companies(url: str, title: str | None) -> dict[str, str]:
    """Kembalikan {perusahaan: "url" | "title" | "both"}."""
    in_url = _hits(url or "")
    in_title = _hits(title or "")
    result = {}
    for company in in_url | in_title:
        if company in in_url and company in in_title:
            result[company] = "both"
        elif company in in_url:
            result[company] = "url"
        else:
            result[company] = "title"
    return result


def filter_lines(lines: Iterable[str]) -> tuple[list[Match], ScanStats]:
    stats = ScanStats()
    matches: list[Match] = []
    for raw in lines:
        line = raw.rstrip("\r\n")
        if not line:
            continue
        stats.rows_scanned += 1
        fields = line.split("\t")
        if len(fields) != N_FIELDS:
            stats.rows_malformed += 1
            continue
        url = fields[COL_URL]
        title = parse_title(fields[COL_EXTRAS])
        companies = match_companies(url, title)
        if not companies:
            continue
        try:
            seen_at = parse_date(fields[COL_DATE])
        except ValueError:
            stats.rows_malformed += 1
            continue
        stats.rows_matched += 1
        tone = parse_tone(fields[COL_TONE])
        for company, where in sorted(companies.items()):
            matches.append(
                Match(
                    record_id=fields[COL_RECORD_ID],
                    seen_at_utc=seen_at,
                    source=fields[COL_SOURCE],
                    url=url,
                    title=title,
                    tone=tone,
                    company=company,
                    matched_in=where,
                )
            )
    return matches, stats
