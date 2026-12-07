"""Compile reviewed catalogue display copy by POI and field source revision."""

import csv
import gzip
import json
from pathlib import Path
import sys

from ourney_travelsync.deployment import DATA

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.import_places import row_to_poi
from app.poi_copy import matching_english_sources, visitor_fields


def english_provider_fields(copy, poi):
    records = matching_english_sources(poi.id, poi.name)
    for field, key in (("name", "name"), ("description_summary", "description")):
        if field not in copy:
            continue
        for record in records:
            # A place's event article belongs to its own source report when a venue article exists.
            if value := record["fields"].get(key):
                source = {k: record[k] for k in ("provider", "source_id", "source_url", "source_date")}
                yield field, {"en": value["text"], "source_url": source["source_url"],
                              "english_source": {**source, "source_field": value["source_field"]}}
                break


def build_translations():
    translations = {}
    for version in (3, 4, 5):
        source = DATA / f"travelsync_poi_metadata_enriched_v{version}.csv"
        with source.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        metadata = {}
        if version in (4, 5):
            with gzip.open(DATA / f"enrichment_v{version}_manifest.json.gz", "rt", encoding="utf-8") as stream:
                metadata = json.load(stream)["payload"]["metadata"]
        for row in rows:
            poi = row_to_poi(row, f"V{version}")
            copy = visitor_fields(metadata.get(poi.id, poi.enriched_metadata), poi.road_address or poi.address,
                                  poi_id=poi.id, name=poi.name, name_ko=poi.name_ko,
                                  category=poi.category, area=poi.area, build=True)
            provider_copy = dict(english_provider_fields(copy, poi))
            for field, value in copy.items():
                published = {k: value[k] for k in ("ko", "en", "parts", "source_url") if value.get(k)}
                if provider := provider_copy.get(field):
                    if field == "description_summary" and published.get("en") and published["en"] != provider["en"]:
                        published["catalogue_en"] = published["en"]
                    published.update(provider)
                if published:
                    revisions = translations.setdefault(poi.id, {}).setdefault(field, {})
                    previous = revisions.setdefault(value["source_revision"], published)
                    if previous != published:
                        raise ValueError(f"Conflicting reviewed translations for {poi.id}/{field}")
    return translations


if __name__ == "__main__":
    payload = json.dumps(build_translations(), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    (DATA / "poi_translations.json.gz").write_bytes(gzip.compress(payload.encode("utf-8"), mtime=0))
