from datetime import datetime, timezone
from pathlib import Path

import pytest

from gkg.parser import filter_lines, match_companies, parse_title, parse_tone

FIXTURE = Path(__file__).parent / "fixtures" / "gkg_sample.tsv"


def make_line(url="https://example.com/a", title="Judul biasa", tone="1.5,2,0.5",
              date="20261206113000", extras_extra=""):
    fields = [""] * 27
    fields[0] = "20261206113000-T1"
    fields[1] = date
    fields[3] = "example.com"
    fields[4] = url
    fields[15] = tone
    fields[26] = f"<PAGE_TITLE>{title}</PAGE_TITLE>{extras_extra}"
    return "\t".join(fields) + "\n"


# ---------- fungsi kecil ----------

def test_parse_title_unescapes_html():
    assert parse_title("<PAGE_TITLE>A &amp; B &#x5DF4;</PAGE_TITLE>") == "A & B 巴"


def test_parse_title_missing():
    assert parse_title("<PAGE_LINKS>x</PAGE_LINKS>") is None


def test_parse_tone():
    assert parse_tone("3.89,4.2,0.3,4.5") == pytest.approx(3.89)
    assert parse_tone("") is None


# ---------- aturan kecocokan ----------

@pytest.mark.parametrize("url,title,expected", [
    ("https://x.com/5g-telkomsel-jaga", None, {"telkom": "url"}),
    ("https://x.com/a", "Indosat Ooredoo Hutchison rilis paket", {"indosat": "title"}),
    ("https://x.com/xl-axiata-merger", "XL Axiata dan Smartfren", {"xlsmart": "both"}),
    ("https://x.com/a", "IndiHome gangguan", {"telkom": "title"}),
])
def test_match_companies(url, title, expected):
    assert match_companies(url, title) == expected


@pytest.mark.parametrize("url,title", [
    ("https://x.com/telkom-kenya-profit", None),
    ("https://x.com/a", "Telkom University buka pendaftaran"),
    ("https://telkom.co.za/news", None),
    ("https://www.telecompaper.com/news/telkom-foundation-donates-ipads-to-special-needs-school--1590886",
     "Telkom Foundation donates iPads to special needs school"),
    ("https://x.com/telekomunikasi", "Pasar telekomunikasi tumbuh"),
])
def test_excluded_or_unrelated(url, title):
    assert match_companies(url, title) == {}


def test_telkom_foundation_with_telkomsel_still_counts():
    assert match_companies("https://x.com/a", "Telkom Foundation dan Telkomsel") == {"telkom": "title"}


def test_excluded_and_valid_mention_still_counts():
    assert match_companies("https://x.com/a", "Telkom University dan Telkomsel kerja sama") == {"telkom": "title"}


# ---------- filter_lines ----------

def test_keyword_only_in_page_links_is_ignored():
    """Derau shangbaoindonesia.com: kata kunci hanya di PAGE_LINKS, bukan judul atau URL."""
    line = make_line(extras_extra="<PAGE_LINKS>https://x.com/telkomsel-promo</PAGE_LINKS>")
    matches, stats = filter_lines([line])
    assert matches == []
    assert stats.rows_scanned == 1 and stats.rows_matched == 0


def test_one_article_two_companies():
    line = make_line(title="Telkomsel dan Indosat bersaing")
    matches, stats = filter_lines([line])
    assert stats.rows_matched == 1
    assert sorted(m.company for m in matches) == ["indosat", "telkom"]


def test_malformed_line_counted_not_crashing():
    matches, stats = filter_lines(["a\tb\tc\n", make_line(title="Telkomsel")])
    assert stats.rows_scanned == 2 and stats.rows_malformed == 1
    assert len(matches) == 1


def test_match_fields():
    m = filter_lines([make_line(url="https://x.com/telkomsel", tone="-2.5,1,3")])[0][0]
    assert m.seen_at_utc == datetime(2026, 12, 6, 11, 30, tzinfo=timezone.utc)
    assert m.tone == pytest.approx(-2.5)
    assert m.matched_in == "url"


# ---------- fixture asli dari GDELT ----------

@pytest.mark.skipif(not FIXTURE.exists(), reason="gkg_sample.tsv belum ada")
def test_real_sample():
    lines = FIXTURE.read_text(encoding="utf-8", errors="replace").splitlines()
    matches, stats = filter_lines(lines)
    assert stats.rows_scanned == 10
    assert stats.rows_malformed == 0
    # Hanya artikel Koran Jakarta yang lolos. Tiga baris shangbaoindonesia.com
    # cocok hanya di kolom 27 di luar PAGE_TITLE, jadi harus tersaring.
    assert stats.rows_matched == 1
    m = matches[0]
    assert m.company == "telkom"
    assert m.source == "koran-jakarta.com"
    assert m.matched_in == "both"
    assert m.title.startswith("Telkom Dukung Penguatan Infrastruktur Digital")
    assert m.tone == pytest.approx(3.894, abs=0.001)
    assert all("shangbaoindonesia" not in x.url for x in matches)
