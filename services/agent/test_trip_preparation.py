"""Trip-preparation questions use saved itinerary facts without a provider."""
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import brain
import main
from request_scope import local_response


DAYS = [
    {"date": "2026-12-06", "items": [{"name": "City Museum", "category": "museum"}]},
    {"date": "2026-12-07", "items": [{"name": "해운대해수욕장", "category": "beach"},
                                    {"name": "Coastal Trail", "category": "hiking"}]},
]


@pytest.fixture
def service(monkeypatch):
    monkeypatch.setattr(brain, "TripData", lambda plan_id: SimpleNamespace(
        get_plan=lambda: {"plan": DAYS if plan_id else None}))

    def forbidden():
        pytest.fail("Packing and clothing questions should use saved trip data before provider selection")

    monkeypatch.setattr(brain, "provider_settings", forbidden)
    return TestClient(main.app)


def test_korean_packing_uses_only_day_two(service):
    response = service.post("/agent/turn", json={
        "message": {"text": "@TravelSync 2일차에 어던 준비물을 가져가면 될까?"},
        "itinerary_id": 1,
    })
    assert response.status_code == 200, response.text
    out = response.json()
    assert "2일차(2026-12-07)" in out["reply"]
    assert "해운대해수욕장" in out["reply"] and "City Museum" not in out["reply"]
    assert all(word in out["reply"] for word in ("보조배터리", "바람이 강하면", "미끄럼 방지", "예보"))
    assert out["proposal"] is None and not out["needs_clarification"]


def test_english_clothing_for_the_saved_trip(service):
    out = service.post("/agent/turn", json={
        "message": {"text": "@TravelSync What clothes would be good to wear?"},
        "itinerary_id": 1,
    }).json()
    assert all(word in out["reply"] for word in ("City Museum", "comfortable walking shoes", "layers", "If rain is expected"))
    assert out["proposal"] is None


def test_preparation_handles_missing_or_out_of_range_dates(service):
    general = service.post("/agent/turn", json={"message": {"text": "What should we pack for day 2?"}}).json()
    assert "no saved itinerary" in general["reply"]
    missing = service.post("/agent/turn", json={
        "message": {"text": "What should we pack for day 4?"}, "itinerary_id": 1,
    }).json()
    assert missing["needs_clarification"] and "2026-12-06, 2026-12-07" in missing["reply"]


def test_out_of_scope_clothing_request_stays_local():
    out = local_response({"message": {"text": "What clothes should I wear to a job interview?"}})
    assert out["tool_calls"][0]["name"] == "scope_guard"
