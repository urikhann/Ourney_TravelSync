import csv
import gzip
import json
from collections import Counter
from urllib.parse import urlsplit

from ourney_travelsync import deployment


DATA = deployment.DATA
GLOSSARY = json.loads((DATA / "poi_glossary.json").read_text(encoding="utf-8"))


def catalogues():
    for version in (3, 4, 5):
        path = DATA / f"travelsync_poi_metadata_enriched_v{version}.csv"
        with path.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        if version == 3:
            metadata = rows
        else:
            with gzip.open(DATA / f"enrichment_v{version}_manifest.json.gz", "rt", encoding="utf-8") as stream:
                metadata = json.load(stream)["payload"]["metadata"].values()
        yield rows, metadata


def values(rows, field):
    for row in rows:
        value = (row.get(field) or "").strip()
        if value.casefold() not in {"", "null", "none", "nan", "n/a"}:
            yield value


def test_glossary_covers_packaged_catalogues():
    terms = GLOSSARY["category_terms"]
    codes = GLOSSARY["category_codes"]
    for rows, metadata in catalogues():
        for row in rows:
            raw = row["category"].strip()
            if raw.isdecimal():
                assert codes[raw] == row["category_name"]
        categories = set(values(rows, "category")) | set(values(rows, "category_name"))
        paths = (codes.get(value, value) for value in categories)
        category_terms = {term.strip() for path in paths for term in path.split(">")}
        for field in ("detailed_category", "food_type"):
            category_terms.update(values(metadata, field))
        assert category_terms <= terms.keys()
        recurring_menus = {text for text, count in Counter(values(metadata, "representative_menu")).items() if count >= 2}
        assert recurring_menus <= GLOSSARY["menu_terms"].keys()
        assert set(values(metadata, "representative_activity")) <= GLOSSARY["activity_terms"].keys()

    assert GLOSSARY["category_ko_overrides"].keys() <= terms.keys()
    for section in ("category_terms", "menu_terms", "activity_terms"):
        assert all(value.strip() for value in GLOSSARY[section].values())


def test_official_names_preserve_catalogue_identity_and_cite_a_source():
    names = GLOSSARY["official_place_names"]
    assert names
    for rows, _ in catalogues():
        original = {row["place_id"]: row["place_name"].strip() for row in rows}
        for poi_id, entry in names.items():
            assert entry["ko"] == original[poi_id]
            assert entry["en"].strip()
            source = urlsplit(entry["source_url"])
            assert source.scheme == "https" and source.hostname
