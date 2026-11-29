import csv
from pathlib import Path

import pytest
from ourney_travelsync.tourism_policy import is_lodging


@pytest.mark.parametrize("record", [
    {"place_name": "더무빙 카라반", "category_name": "레포츠"},
    {"cat3": "A03021700", "place_name": "지오클럽"},
    {"category": "32"}, {"cat1": "B02"},
    {"enriched_metadata": {"detailed_category_raw": "숙박 > 캠핑 > 카라반"}},
    {"feature_rules": "tour:cat3=A03021700; tour:type=28", "name": "장안캠프"},
    {"category_name": "여행 > 숙박 > 호텔"}, {"category_name": "Accommodation > hostel"},
])
def test_lodging_is_not_a_tourist_visit(record):
    assert is_lodging(record)


@pytest.mark.parametrize("record", [
    {"name": "캠핑 카페", "category": "음식점 > 카페"},
    {"name": "카라반 용품", "category": "쇼핑 > 캠핑용품"},
    {"name": "Camping shop", "category": "쇼핑 > 캠핑장비"},
    {"name": "Museum", "description_raw": "Near a hotel and a caravan campsite"},
    {"name": "해운대온천", "category": "관광지"},
    {"name": "파라다이스호텔 부산 오션스파씨메르", "category_name": "여행 > 관광,명소 > 온천"},
    {"name": "부산 공원", "category_name": "여행 > 공원"},
])
def test_normal_attractions_and_camping_shops_are_preserved(record):
    assert not is_lodging(record)


def test_packaged_campsites_are_detected_without_modifying_the_snapshot():
    path = Path(__file__).resolve().parents[1] / "src/ourney_travelsync/data/travelsync_poi_metadata_enriched_v4.csv"
    original = path.read_bytes()
    with path.open(encoding="utf-8-sig", newline="") as stream:
        campsites = [r for r in csv.DictReader(stream) if r["cat3"] == "A03021700"]
    assert {"tour:2747589", "tour:2749611", "tour:2734243"} <= {r["place_id"] for r in campsites}
    assert all(is_lodging(r) for r in campsites)
    assert path.read_bytes() == original
