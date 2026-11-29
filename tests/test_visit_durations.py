import pytest

from ourney_travelsync.visit_durations import default_duration, named_duration
from ourney_travelsync.tourism_policy import spa_duration


@pytest.mark.parametrize("name", ["해운대온천", "부산 찜질방", "온천 찜질방", "온천장", "가족온천탕"])
def test_spa_names_get_three_hours_regardless_of_category(name):
    assert named_duration(name) == 180
    assert default_duration({"relax": 1}, name) == 180
    assert default_duration({"cafe": 1}, name) == 180


@pytest.mark.parametrize("name", [None, "", "해운대 해수욕장", "부산 스파"])
def test_other_names_keep_existing_category_defaults(name):
    assert named_duration(name) is None
    assert default_duration({"cafe": 1}, name) == 45
    assert default_duration({"history": 1}, name) == 90
    assert default_duration({"relax": 1}, name) == 60


@pytest.mark.parametrize("category,metadata", [
    ("여행 > 관광,명소 > 온천", {}),
    ("관광지", {"detailed_category": "온천"}),
    ("관광지", {"detailed_category_raw": "여행 > 휴양 > 찜질방"}),
    ("Travel > Hot springs", {}),
])
def test_bathing_category_without_spa_keyword_in_name_gets_three_hours(category, metadata):
    assert named_duration("허심청 호텔농심") is None
    assert spa_duration("허심청 호텔농심", category, metadata) == 180
    assert default_duration({"relax": 1}, "허심청 호텔농심", category, metadata) == 180


def test_nearby_hot_spring_in_description_does_not_change_duration():
    metadata = {"description_summary": "온천과 찜질방 근처에 있는 카페"}
    assert spa_duration("Test cafe", "음식점 > 카페", metadata) is None
    assert default_duration({"cafe": 1}, "Test cafe", "음식점 > 카페", metadata) == 45
