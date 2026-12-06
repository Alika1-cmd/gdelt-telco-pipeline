import json
from pathlib import Path

F = Path("tests/fixtures")


def load(name):
    p = F / name
    if not p.exists():
        return "FILE TIDAK ADA"
    txt = p.read_text(encoding="utf-8").strip()
    if not txt:
        return "KOSONG"
    try:
        return json.loads(txt)
    except json.JSONDecodeError:
        return "BUKAN JSON: " + txt[:150]


def arts(name):
    d = load(name)
    if isinstance(d, dict):
        return d.get("articles", [])
    return []


print("=== JUMLAH ARTIKEL PER FILE ===")
for p in sorted(F.glob("*.json")):
    if p.name.startswith(("artlist_", "test_")):
        print(f"{p.name:28} {len(arts(p.name))}")

a = arts("artlist_telkom.json")
print("\n=== ARTIKEL PERTAMA (telkom) ===")
if a:
    print(json.dumps(a[0], indent=2, ensure_ascii=False))
    fields = sorted({k for x in a for k in x})
    print("Semua field:", fields)
    print("Ada field tone?", "tone" in fields)
    print("Contoh seendate:", [x.get("seendate") for x in a[:3]])
    print("Nilai sourcecountry:", sorted({str(x.get("sourcecountry")) for x in a}))
else:
    print("tidak ada artikel:", load("artlist_telkom.json"))

print("\n=== sourcecountry: nama vs FIPS ===")
n = {x.get("url") for x in arts("test_sc_name.json")}
f = {x.get("url") for x in arts("test_sc_fips.json")}
print("nama:", len(n), "fips:", len(f), "irisan:", len(n & f))

print("\n=== LOOKBACK 5 BULAN ===")
lb = arts("test_lookback_5mo.json")
dates = sorted(x.get("seendate", "") for x in lb)
print("jumlah:", len(lb), "terlama:", dates[:1], "terbaru:", dates[-1:])

print("\n=== TIMELINE ===")
for name in ["tone_1m_telkom.json", "volraw_1m_telkom.json", "tone_24h_telkom.json"]:
    d = load(name)
    print(name, "->", d if isinstance(d, str) else json.dumps(d, ensure_ascii=False)[:500])
