"""Combined chat edits prepare and publish exactly one validated draft."""
import pytest

from app import config, drive_planning, planning_intents, services
from app.db import SessionLocal
from app.models import Poi

from .test_conversation_actions import post
from .test_optimizer_integration import audits, c, configuration, generate, ready
from .test_proposal_approval import current_plan, replacement_fixture_clock, vote


@pytest.mark.parametrize("text,scopes", [
    ("@ai Remove Museum and add Cafe on 2026-11-06 at 15:30", ["remove_poi", "add_poi"]),
    ("@ai 미술관을 빼줘 그리고 동백공원을 추가해줘", ["remove_poi", "add_poi"]),
    ("@ai 미술관을 수족관으로 바꿔줘 그리고 2026-11-07에 동백공원을 추가해줘", ["replace_poi", "add_poi"]),
    ("@ai Replace Museum with Cafe Rooftop on 2026-11-06; remove Beach", ["replace_poi", "remove_poi"]),
])
def test_explicit_compound_commands(text, scopes):
    actions = planning_intents.extract_batch(text)
    assert [a["action_type"] for a in actions] == scopes
    if "15:30" in text:
        assert actions[1]["date"] == "2026-11-06" and actions[1]["start_min"] == 930
    if "Cafe Rooftop" in text:
        assert actions[0]["date"] == "2026-11-06"
        assert actions[0]["constraints"]["replacement_poi_name"] == "Cafe Rooftop"
    if "수족관" in text:
        assert actions[0]["constraints"]["replacement_poi_name"] == "수족관"
        assert actions[1]["date"] == "2026-11-07"


@pytest.mark.parametrize("mode,days", [("walk", ("2026-11-06",)), ("drive", ("2026-11-06", "2026-11-07"))])
def test_combined_edits_are_all_or_nothing_and_approved_once(
    planning_adapter, replacement_fixture_clock, monkeypatch, mode, days,
):
    monkeypatch.setattr(config, "OPTIMIZER_SEARCH_SECONDS", 12)
    owner, trip_id, rec = ready(individual_method="feature_mean", days=days)
    body = configuration(days)
    day, add_day = days[0], days[-1]
    first, second = "bmuseum", "gwangalli"
    body.update(transport_mode=mode, daily_composition=dict(min_activities=0, min_activity_categories=0, meal_windows=[]),
                gap_policy=dict(enabled=False), locked_items=[dict(poi_id=first, date=day, start_min=600),
                                                            dict(poi_id=second, date=day, start_min=810)])
    extra = "xsky"
    if len(days) > 1:
        body["locked_items"].append(dict(poi_id=extra, date=add_day, start_min=600))

    def selected_routes(request, response):
        if "route_legs" in request:
            requested = {(e["date"], e["origin"], e["destination"]) for e in request["route_legs"]}
            response["edges"] = [e for e in response["edges"] if (e["date"], e["origin"], e["destination"]) in requested]
            response["routing_attempts"] = {}
        return response

    def initial_routes(request, response):
        allowed = {lock["poi_id"] for lock in body["locked_items"]} | set(request["points"])
        response["edges"] = [e for e in response["edges"] if {e["origin"], e["destination"]} <= allowed]
        return selected_routes(request, response)

    planning_adapter.transform = initial_routes
    with monkeypatch.context() as initial:
        if mode == "drive":
            draft_edges = drive_planning.draft_edges

            def initial_estimates(request, context):
                allowed = {lock["poi_id"] for lock in body["locked_items"]} | set(context["points"])
                return (edge for edge in draft_edges(request, context) if {edge.origin, edge.destination} <= allowed)

            initial.setattr(drive_planning, "draft_edges", initial_estimates)
        generated = generate(owner, trip_id, body)
    assert generated.status_code == 200, generated.text
    original = generated.json()["plans"][0]
    stop = next(v for v in original["days"][0]["items"] if v["poi_id"] == second)
    unlock = c.post(f"/trips/{trip_id}/itineraries/{original['id']}/lock", headers=owner,
                    json={"item_id": f"{day}@{stop['start']}", "locked": False, "expected_revision": 0})
    assert unlock.status_code == 200, unlock.text
    original = unlock.json()["plans"][0]
    request = audits(trip_id)[0].optimizer_request
    used = {v["poi_id"] for d in original["days"] for v in d["items"]}
    addition = next(p["poi_id"] for p in request["candidates"] if p["poi_id"] not in used
                    and add_day in (p["allowed_dates"] or []) and p["visit_category"] == "activity"
                    and p["duration_min"]["value"] <= 90)
    with SessionLocal() as db:
        names = {pid: db.get(Poi, (pid, rec["dataset_version"])).name for pid in (first, second, addition)}

    def no_model(_):
        pytest.fail("Explicit batch editing should use the validated planner directly")

    monkeypatch.setattr(services, "agent_turn", no_model)
    planning_adapter.transform = selected_routes
    impossible = post(owner, trip_id, f"@ai Remove {names[first]} and add {names[addition]}")
    assert impossible["agent"]["reason"] == "locked_activity_conflict"
    assert impossible["agent"]["proposal"] is None
    assert current_plan(owner, trip_id) == original
    assert len(audits(trip_id)) == 1

    command = f"@ai Remove {names[second]} and add {names[addition]} on {add_day} at 13:30"

    def unknown_hours(request, response):
        for poi in response["pois"]:
            if poi["poi_id"] == addition:
                poi["operations"][add_day]["openings"] = {}
        return selected_routes(request, response)

    planning_adapter.transform = unknown_hours
    unverified = post(owner, trip_id, command)
    assert unverified["agent"]["proposal"] is None, unverified
    assert current_plan(owner, trip_id) == original
    assert not any(run.status == "VALIDATED" for run in audits(trip_id))

    planning_adapter.transform = selected_routes
    answer = post(owner, trip_id, command)
    agent = answer["agent"]
    assert agent["action_type"] == "edit_batch" and agent["validation_status"] == "PASSED", answer
    assert agent["proposal_status"] == "PENDING"
    assert agent["proposal"]["remove_item_ids"] == [f"{day}@{stop['start']}"]
    assert agent["proposal"]["add"] == [{"poi_id": addition, "date": add_day, "start": "13:30"}]
    assert agent["affected_dates"] == list(days)
    assert current_plan(owner, trip_id) == original

    planning_adapter.transform = unknown_hours
    rejected = vote(owner, trip_id, answer["id"])
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["messages"][0]["agent"]["proposal_status"] == "FAILED"
    assert current_plan(owner, trip_id) == original

    planning_adapter.transform = selected_routes
    answer = post(owner, trip_id, command)
    approved = vote(owner, trip_id, answer["id"])
    assert approved.status_code == 200, approved.text
    assert approved.json()["messages"][0]["agent"]["proposal_status"] == "APPLIED"
    current = c.get(f"/trips/{trip_id}/itineraries", headers=owner).json()
    new = next(p for p in current["plans"] if p["id"] == current["chosen_id"])
    assert len(current["plans"]) == 2
    new_starts = {v["poi_id"]: (d["date"], v["start"]) for d in new["days"] for v in d["items"]}
    expected = {first: (day, "10:00"), addition: (add_day, "13:30")}
    if len(days) > 1:
        expected[extra] = (add_day, "10:00")
    assert new_starts == expected
