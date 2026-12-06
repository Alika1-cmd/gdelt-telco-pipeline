"""M1 v2: ambil fixture GDELT dengan hati-hati.
Melewati file yang sudah berisi JSON valid, mencetak progres langsung,
dan mengurutkan panggilan dari yang paling penting."""
import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote, urlencode

import requests

API = "https://api.gdeltproject.org/api/v2/doc/doc"
OUT = Path("tests/fixtures")
OUT.mkdir(parents=True, exist_ok=True)

GAP = 20       # detik jeda setelah tiap panggilan
BACKOFF = 90   # detik menunggu setelah kena rate limit
TIMEOUT = 60   # detik batas satu permintaan

QUERIES = {
    "telkom": '("Telkom Indonesia" OR TLKM)',
    "indosat": '("Indosat Ooredoo" OR Indosat)',
    "xlsmart": '(XLSmart OR "XL Axiata" OR Smartfren)',
}


def log(msg):
    print(msg, flush=True)


def fmt(dt):
    return dt.strftime("%Y%m%d%H%M%S")


def is_valid(path):
    if not path.exists():
        return False
    txt = path.read_text(encoding="utf-8").strip()
    if not txt:
        return False
    try:
        json.loads(txt)
        return True
    except json.JSONDecodeError:
        return False


def call(name, **params):
    path = OUT / name
    if is_valid(path):
        log(f"{name:28} sudah ada, dilewati")
        return
    params.setdefault("format", "json")
    url = f"{API}?{urlencode(params, quote_via=quote)}"
    status, body, dur = 0, "", 0.0
    for attempt in range(2):
        t0 = time.time()
        try:
            r = requests.get(url, timeout=TIMEOUT)
            status = r.status_code
            body = r.content.decode("utf-8", errors="replace")
        except requests.RequestException as e:
            status, body = 0, ""
            log(f"{name:28} ERROR JARINGAN: {type(e).__name__}")
        dur = time.time() - t0
        limited = status == 429 or "Please limit requests" in body[:200]
        if limited and attempt == 0:
            log(f"{name:28} kena rate limit setelah {dur:.0f}s, menunggu {BACKOFF}s")
            time.sleep(BACKOFF)
            continue
        break
    path.write_text(body, encoding="utf-8")
    try:
        data = json.loads(body) if body.strip() else {}
        info = f"keys={list(data)}" if isinstance(data, dict) else f"tipe={type(data).__name__}"
        if isinstance(data, dict) and "articles" in data:
            info += f" n_articles={len(data['articles'])}"
    except json.JSONDecodeError:
        info = f"BUKAN JSON: {body[:80]!r}"
    log(f"{name:28} HTTP {status} {len(body):>7}B {dur:.0f}s {info}")
    time.sleep(GAP)


now = datetime.now(timezone.utc)
q = QUERIES["telkom"]

# Bagian 1: menjawab pertanyaan bagian 15 PRD
call("artlist_telkom.json", query=q, mode="ArtList", maxrecords=250, sort="DateDesc", timespan="1w")
call("test_sc_name.json", query=f"{q} sourcecountry:indonesia", mode="ArtList", maxrecords=100, timespan="1m")
call("test_sc_fips.json", query=f"{q} sourcecountry:ID", mode="ArtList", maxrecords=100, timespan="1m")
call("test_lookback_5mo.json", query=q, mode="ArtList", maxrecords=50,
     startdatetime=fmt(now - timedelta(days=150)), enddatetime=fmt(now - timedelta(days=143)))
call("test_tone_neg.json", query=f"{q} tone<-5", mode="ArtList", maxrecords=50, timespan="1m")
log("BAGIAN 1 SELESAI (boleh dihentikan dengan Ctrl+C dan dilanjutkan nanti)")

# Bagian 2: fixture lengkap untuk tiga perusahaan
for c, qc in QUERIES.items():
    call(f"artlist_{c}.json", query=qc, mode="ArtList", maxrecords=250, sort="DateDesc", timespan="1w")
    call(f"tone_1m_{c}.json", query=qc, mode="TimelineTone", timespan="1m")
    call(f"volraw_1m_{c}.json", query=qc, mode="TimelineVolRaw", timespan="1m")
    call(f"tone_24h_{c}.json", query=qc, mode="TimelineTone", timespan="24h")

log("SELESAI")