"""Whole-day walking repair on an isolated synthetic catalogue and route adapter."""
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from sqlalchemy import select

from app import replacements, services
from app.db import SessionLocal
from app.import_places import import_rows
from app.models import DatasetVersion, OptimizationRun, Poi
from .test_flow import FEATURES
from .test_optimizer_integration import ready, generate, configuration, c, stable_optimizer_seed
from .test_proposal_approval import current_plan, vote
from .test_conversation_actions import post


@pytest.fixture
def seated_catalogue():
    version = "synthetic-seated-" + uuid4().hex
    rows = []
    for pid, feature, name in (
        ("heavy-nature", "nature", "Synthetic outdoor trail"),
        ("heavy-history", "history", "Synthetic walking tour"),
        ("light-art", "art", "Synthetic seated art activity"),
        ("light-fun", "entertainment", "Synthetic seated indoor activity"),
        ("lunch", "food", "Synthetic lunch restaurant"),
        ("dinner", "food", "Synthetic dinner restaurant"),
        ("pocha", "food", "Synthetic 포차"),
        ("cafe", "cafe", "Synthetic rest cafe"),
    ):
        rows.append(dict(place_id=pid, place_name=name, latitude="35.15", longitude="129.1",
                         category_name="음식점" if feature == "food" else feature,
                         **{f: str(int(f == feature)) for f in FEATURES}))
    with SessionLocal() as db:
        active = list(db.scalars(select(DatasetVersion).where(DatasetVersion.status == "ACTIVE")))
        previous_ids = [v.version for v in active]
        import_rows(db, rows, list(rows[0]), version, "synthetic-only")
        for p in db.scalars(select(Poi).where(Poi.dataset_version == version)):
            p.indoor = not p.id.startswith("heavy-")
            p.walking_level = 1 if p.id.startswith("heavy-") else 0.1 if p.id in {"lunch", "dinner", "pocha", "cafe"} else 0
        db.commit()
    try:
        yield version
    finally:
        with SessionLocal() as db:
            db.get(DatasetVersion, version).status = "ARCHIVED"
            for previous_id in previous_ids:
                db.get(DatasetVersion, previous_id).status = "ACTIVE"
            db.commit()


@pytest.mark.parametrize("mode,no_walking,pocha_detour", [
    ("walk", False, False), ("drive", False, False), ("drive", True, False), ("walk", False, True),
])
def test_whole_day_replan_preserves_seated_visits_or_original_and_requires_vote(
    seated_catalogue, planning_adapter, monkeypatch, mode, no_walking, pocha_detour,
):
    monkeypatch.setattr(replacements, "current_time", lambda: datetime(2026, 11, 5, 20, tzinfo=timezone.utc))
    if no_walking:
        with SessionLocal() as db:
            for p in db.scalars(select(Poi).where(Poi.dataset_version == seated_catalogue)):
                p.walking_level = 0
            db.commit()
    h, tid, _ = ready(individual_method="feature_mean")
    body = configuration()
    body["transport_mode"] = mode
    body["days"][0]["end_min"] = 1320
    body["daily_composition"] = {"evening_enabled": True}
    if mode == "drive":
        def selected_routes(request, response):
            legs = {(l["date"], l["origin"], l["destination"]) for l in request.get("route_legs", [])}
            response["edges"] = [e for e in response["edges"] if (e["date"], e["origin"], e["destination"]) in legs]
            response["routing_attempts"] = request.get("routing_attempts", {})
            for edge in response["edges"]:
                edge["walk_minutes"] = 0
            return response
        planning_adapter.transform = selected_routes
    elif pocha_detour:
        def long_walk(request, response):
            for edge in response["edges"]:
                if "pocha" in (edge["origin"], edge["destination"]):
                    edge["walk_minutes"] = edge["duration_minutes"] = 20
            return response
        planning_adapter.transform = long_walk
    response = generate(h, tid, body)
    assert response.status_code == 200, response.text
    original = current_plan(h, tid)
    original_ids = {v["poi_id"] for d in original["days"] for v in d["items"]}
    seated = {"pocha", "cafe", "lunch", "dinner"}
    assert seated | {"heavy-nature", "heavy-history"} <= original_ids
    async def forbidden(*args):
        pytest.fail("Walking shortcuts must use the planner rather than an LLM")
    monkeypatch.setattr(services, "agent_turn", forbidden)
    answer = post(h, tid, "@TravelSync We're tired — please replan today's whole day to minimize walking.")
    if no_walking:
        assert answer["agent"].get("reason") == "no_comfort_improvement", answer
        assert answer["agent"].get("proposal") is None
        assert current_plan(h, tid) == original
        return
    assert answer["agent"].get("validation_status") == "PASSED", answer
    assert "Estimated activity and route walking:" in answer["text"]
    assert current_plan(h, tid) == original  # Draft is private until a vote applies it.
    with SessionLocal() as db:
        draft = db.get(OptimizationRun, answer["agent"]["draft_id"])
        ids = {v["poi_id"] for d in draft.response["days"] for v in d["items"]}
        assert seated - ({"pocha"} if pocha_detour else set()) <= ids
        assert ("pocha" in ids) is (not pocha_detour)
        assert not {"heavy-nature", "heavy-history"}.intersection(ids)
        comfort = draft.input["replacement"]["comfort"]
        assert comfort["after"] < comfort["before"]
        assert comfort["proposed"]["removed_seated_poi_ids"] == (["pocha"] if pocha_detour else [])
        assert comfort["proposed"]["estimated_walking_minutes"] < comfort["baseline"]["estimated_walking_minutes"]
        assert set(draft.optimizer_request["walking_retention"]["2026-11-06"]) == seated
        if pocha_detour:
            assert "It also removes 1 seated meal/rest stop" in answer["text"]
            assert (comfort["baseline"]["estimated_walking_minutes"] - comfort["proposed"]["estimated_walking_minutes"]
                    > comfort["proposed"]["seated_removal_penalty_minutes"])
    applied = vote(h, tid, answer["id"])
    assert applied.status_code == 200, applied.text
    assert applied.json()["messages"][0]["agent"]["proposal_status"] == "APPLIED"
    updated = current_plan(h, tid)
    assert seated - ({"pocha"} if pocha_detour else set()) <= {v["poi_id"] for d in updated["days"] for v in d["items"]}
    plans = c.get(f"/trips/{tid}/itineraries", headers=h).json()["plans"]
    assert any(p["id"] == original["id"] for p in plans)
