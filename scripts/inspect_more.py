import json
from collections import Counter
from pathlib import Path

F = Path("tests/fixtures")
NAMES = [
    "artlist_telkom.json", "artlist_indosat.json", "artlist_xlsmart.json",
    "test_sc_fips.json", "test_sc_name.json", "test_lookback_5mo.json",
]

for name in NAMES:
    try:
        arts = json.loads((F / name).read_text(encoding="utf-8")).get("articles", [])
    except (OSError, json.JSONDecodeError, AttributeError):
        print(f"\n{name}: belum valid")
        continue
    dates = sorted(a.get("seendate", "") for a in arts)
    print(f"\n{name}: {len(arts)} artikel")
    print("  field:", sorted({k for a in arts for k in a}))
    print("  bahasa:", dict(Counter(a.get("language") for a in arts)))
    print("  negara:", dict(Counter(a.get("sourcecountry") for a in arts)))
    print("  domain teratas:", Counter(a.get("domain") for a in arts).most_common(5))
    print("  rentang seendate:", dates[:1], "sampai", dates[-1:])
    for a in arts[:3]:
        print("  -", a.get("seendate"), "|", a.get("domain"), "|", a.get("title"))