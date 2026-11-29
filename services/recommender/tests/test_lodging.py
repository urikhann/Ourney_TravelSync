from test_service import client, req
from ourney_travelsync import FEATURE_NAMES


def test_lodging_is_removed_before_candidate_ranking():
    request = req(individual_method="feature_mean")
    request["poi_snapshot"] = [
        dict(place_id=pid, dataset_version=request["dataset_version"], latitude=35.1, longitude=129.1,
             category_name=category, **dict.fromkeys(FEATURE_NAMES, 1))
        for pid, category in [("lodging", "숙박 > 캠핑 > 카라반"), ("visit", "문화 > 박물관")]]
    response = client.post("/recommend", json=request)
    assert response.status_code == 200, response.text
    assert [p["poi_id"] for p in response.json()["group"]] == ["visit"]
    assert any(p["poi_id"] == "lodging" and p["rule"] == "lodging" for p in response.json()["removed"])
