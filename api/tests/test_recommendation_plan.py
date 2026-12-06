"""Direct selection uses the real candidate retrieval, solver and final validation."""
from copy import deepcopy

from app import config, services

from .conftest import real_rec
from .test_optimizer_integration import audits, c, ready


def test_must_visit_dates_use_the_optimizer_closure_facts_without_routing(monkeypatch):
    dates = ("2026-11-06", "2026-11-07", "2026-11-08")
    headers, trip_id, rec = ready(individual_method="feature_mean", days=dates)
    closed, open_or_unknown = [p["poi_id"] for p in rec["group"][:2]]
    seen = []

    async def operating_snapshot(request, *, selected=False):
        assert selected and request["route_legs"] == []
        assert [day["date"] for day in request["days"]] == list(dates)
        assert request["dataset_version"] == rec["dataset_version"]
        seen.append(request)
        known = {"status": "KNOWN", "source": "test schedule", "verified_at": "2026-11-01T00:00:00Z"}
        provisional = {**known, "status": "ESTIMATED", "source": "provisional-hours:test",
                       "rule_version": "provisional-hours-1.0"}
        return {
            **{k: request[k] for k in ("schema_version", "context_id", "dataset_version", "transport_mode")},
            "operating_snapshot_id": "fixture", "routing_version": "fixture", "routing_attempts": {}, "edges": [],
            "pois": [
                {"poi_id": closed, "operations": {
                    dates[0]: {"closed": {**known, "value": True}},
                    dates[1]: {"closed": {**provisional, "value": True}},
                }},
                {"poi_id": open_or_unknown, "operations": {
                    dates[0]: {"closed": {**known, "value": False}},
                    dates[1]: {"closed": {"status": "ESTIMATED", "value": True}},
                }},
            ],
        }

    monkeypatch.setattr(services, "planning_data", operating_snapshot)
    response = c.post(f"/trips/{trip_id}/planning-closures", headers=headers,
                      json={"poi_ids": [closed, open_or_unknown, closed]})
    assert response.status_code == 200, response.text
    assert response.json() == {closed: list(dates[:2]), open_or_unknown: []}
    assert seen[0]["pois"] == [{"poi_id": closed}, {"poi_id": open_or_unknown}]
    assert audits(trip_id) == []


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
