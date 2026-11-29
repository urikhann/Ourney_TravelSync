"""Lodging is kept in the catalogue but excluded from tourist visits.

Classification uses category fields, never nearby-hotel descriptions. Check-in
and checkout are not opening hours. Day-use support requires a separate policy.
"""
from collections.abc import Mapping
import re


def spa_duration(name=None, category=None, metadata=None):
    """Three-hour estimate from a spa name or structured bathing category.

    Descriptions are intentionally excluded: a nearby hot spring is not evidence
    that the place itself is a bathing venue.
    """
    if any(term in (name or "") for term in ("찜질방", "온천")):
        return 180
    meta = metadata if isinstance(metadata, Mapping) else {}
    classification = " ".join(str(v or "") for v in
        (category, meta.get("detailed_category"), meta.get("detailed_category_raw"),
         meta.get("category_name")))
    return 180 if re.search(r"온천|찜질방|\b(?:hot springs?|jjimjilbang)\b", classification, re.I) else None


def is_lodging(record):
    if not isinstance(record, Mapping):
        record = {k: getattr(record, k, None) for k in
                  ("name", "category", "kind", "feature_rules", "enriched_metadata")}
    meta = record.get("enriched_metadata") or {}
    if not isinstance(meta, Mapping):
        meta = {}
    fields = {**meta, **{k: v for k, v in record.items() if v is not None}}
    if (str(fields.get("category", "")) == "32"
            or str(fields.get("contenttypeid", "")) == "32"
            or str(fields.get("cat1", "")).startswith("B02")
            or str(fields.get("cat3", "")) == "A03021700"
            or "A03021700" in str(fields.get("feature_rules", ""))):
        return True
    classification = " ".join(str(fields.get(k) or "") for k in
        ("category_name", "category", "kind", "detailed_category_raw", "detailed_category"))
    if "숙박" not in classification and re.search(r"음식|카페|용품|판매|장비|\b(?:cafe|restaurant|equipment|shop)\b", classification, re.I):
        return False
    if re.search(r"숙박|캠핑장|야영장|카라반|캐러밴|글램핑|펜션|호텔|모텔|리조트|게스트하우스|민박|"
                 r"\b(?:lodging|accommodation|hotel|motel|hostel|guesthouse|caravan|campground|campsite|glamping)\b",
                 classification, re.I):
        return True
    # A separately classified attraction inside a hotel is still a tourist visit.
    if re.search(r"온천|찜질방|목욕|스파|박물관|미술관|공원|\b(?:spa|museum|gallery|park)\b", classification, re.I):
        return False
    name = str(fields.get("place_name") or fields.get("name") or "")
    return bool(re.search(r"카라반|캐러밴|글램핑|캠핑장|야영장|펜션|게스트하우스|민박|(?:호텔|모텔|리조트)(?:\s|$)|"
                          r"\b(?:caravan|campground|campsite|glamping|hotel|motel|hostel|guesthouse)\b", name, re.I))
