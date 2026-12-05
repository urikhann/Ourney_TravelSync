"""Direct selection uses the real candidate retrieval, solver and final validation."""
from copy import deepcopy

from app import config

from .conftest import real_rec
from .test_optimizer_integration import audits, c, ready


def test_build_around_selected_recommendations_and_keep_saved_plan(planning_adapter, monkeypatch):
    monkeypatch.setattr(config, "OPTIMIZER_SEARCH_SECONDS", 8)
    monkeypatch.setattr(real_rec, "trip_seed", lambda _: 0)

    def selected_routes(request, response):
        requested = {(leg["date"], leg["origin"], leg["destination"]) for leg in request["route_legs"]}
        response["edges"] = [edge for edge in response["edges"]
                             if (edge["date"], edge["origin"], edge["destination"]) in requested]
        response["routing_attempts"] = {}
        return response

    planning_adapter.transform = selected_routes
    headers, trip_id, rec = ready(individual_method="feature_mean")
    path = f"/trips/{trip_id}/itineraries"
    selected = [p["poi_id"] for p in rec["group"][:2]]
    assert len(selected) == 2
    day = "2026-11-06"
    point = dict(label="Explicit fixture endpoint", latitude=35.15, longitude=129.1)
    body = dict(transport_mode="drive",
                days=[dict(date=day, start_min=540, end_min=1080, start_point=point, end_point=point)],
                daily_composition=dict(min_activities=0, min_activity_categories=0, meal_windows=[]),
                gap_policy=dict(enabled=False),
                locked_items=[dict(poi_id=pid, date=day) for pid in selected])
    request = dict(configuration=body, recommendation_run_id=rec["run_id"], base_plan_id=None,
                   selected_poi_ids=selected)

    def generate(payload):
        return c.post(f"{path}/from-recommendations", headers=headers, json=payload)

    assert generate({**request, "recommendation_run_id": -1}).status_code == 409
    assert generate({**request, "selected_poi_ids": ["not-recommended"]}).status_code == 422
    response = generate(request)
    assert response.status_code == 200, (selected, response.text)
    original = response.json()["plans"][0]
    assert {item["poi_id"] for item in original["days"][0]["items"] if item["locked"]} == set(selected)
    assert original["days"][0]["return_travel_minutes"] == 10
    assert not audits(trip_id)[0].optimizer_request["provisional"]
    vote = c.post(f"/itineraries/{original['id']}/vote", headers=headers)
    assert vote.status_code == 200, vote.text

    request["base_plan_id"] = original["id"]
    dropped = generate({**request, "selected_poi_ids": selected[:1],
                        "configuration": {**body, "locked_items": body["locked_items"][:1]}})
    assert dropped.status_code == 409, dropped.text
    failed = generate({**request, "configuration": {**body, "max_leg_minutes": 9}})
    assert failed.status_code == 409, failed.text
    short_day = deepcopy(body)
    short_day["days"][0]["end_min"] = short_day["days"][0]["start_min"] + 1
    failed = generate({**request, "configuration": short_day})
    assert failed.status_code == 409, failed.text

    saved = c.get(path, headers=headers).json()
    assert [plan["id"] for plan in saved["plans"]] == [original["id"]]
    assert saved["my_vote"] == original["id"]

    rebuilt = generate(request)
    assert rebuilt.status_code == 200, rebuilt.text
    view = rebuilt.json()
    assert [plan["letter"] for plan in view["plans"]] == ["B", "A"]
    assert view["plans"][1] == saved["plans"][0]
    assert view["chosen_id"] == original["id"]
