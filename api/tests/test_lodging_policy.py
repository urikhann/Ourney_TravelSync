import asyncio
from datetime import date

import pytest
from fastapi import HTTPException
from app import services
from app.db import SessionLocal
from app.models import Poi
from app.routes.pois import poi_availability
from .test_optimizer_integration import ready, generate, configuration, audits, c, stable_optimizer_seed


@pytest.fixture
def lodging():
    h, tid, rec = ready(individual_method="feature_mean")
    version = rec["dataset_version"]
    with SessionLocal() as db:
        p = db.get(Poi, ("bmuseum", version))
        old = p.name, p.feature_rules
        p.name = "더무빙 카라반"
        p.feature_rules = "tour:cat3=A03021700"
        db.commit()
    try:
        yield h, tid, version
    finally:
        with SessionLocal() as db:
            p = db.get(Poi, ("bmuseum", version))
            p.name, p.feature_rules = old
            db.commit()


def test_lodging_detail_has_no_visit_duration_and_is_not_searchable(lodging):
    h, tid, version = lodging
    detail = c.get("/pois/bmuseum", params={"version": version}, headers=h)
    assert detail.status_code == 200
    assert detail.json()["duration_min"] is None
    assert detail.json()["field_status"]["duration"] == "NOT_APPLICABLE"
    assert detail.json()["field_status"]["tourism"] == "EXCLUDED_LODGING"
    options = c.get(f"/trips/{tid}/planning-places", params={"q": "카라반"}, headers=h)
    assert options.status_code == 200 and options.json() == []
    with SessionLocal() as db:
        assert db.get(Poi, ("bmuseum", version)).duration_min is not None


def test_regular_recommendations_exclude_lodging_by_source_rule(lodging):
    h, tid, version = lodging
    with SessionLocal() as db:
        p = db.get(Poi, ("bmuseum", version))
        p.name = "Unobvious venue"
        db.commit()
    response = c.post(f"/trips/{tid}/recommendations", headers=h,
                      json={"group_k": 30, "individual_method": "feature_mean"})
    assert response.status_code == 200, response.text
    assert "bmuseum" not in {p["poi_id"] for p in response.json()["group"]}
    assert any(p["poi_id"] == "bmuseum" and p["rule"] == "lodging" for p in response.json()["removed"])


def test_lodging_availability_never_treats_checkin_as_opening_hours(lodging, monkeypatch):
    _, _, version = lodging
    async def forbidden(*args):
        pytest.fail("Lodging must not call the tourist availability checker")
    monkeypatch.setattr(services, "check_availability", forbidden)
    with SessionLocal() as db, pytest.raises(HTTPException) as error:
        asyncio.run(poi_availability("bmuseum", day=date(2026, 11, 6), version=version, db=db))
    assert error.value.status_code == 422 and error.value.detail == "lodging_visit_not_applicable"


@pytest.mark.parametrize("field", ["locked_items", "duration_overrides"])
def test_lodging_cannot_be_forced_into_planning(lodging, monkeypatch, field):
    h, tid, _ = lodging
    async def forbidden(*args, **kwargs):
        pytest.fail("Lodging must be rejected before retrieval or routing")
    monkeypatch.setattr(services, "planning_candidates", forbidden)
    body = configuration()
    body[field] = ([dict(poi_id="bmuseum", date="2026-11-06")] if field == "locked_items" else {"bmuseum": 60})
    assert generate(h, tid, body).status_code == 422


def test_new_validated_plan_excludes_lodging(lodging, planning_adapter, monkeypatch):
    h, tid, _ = lodging
    captured = []
    original = services.planning_candidates
    async def capture(payload):
        captured.append(payload)
        return await original(payload)
    monkeypatch.setattr(services, "planning_candidates", capture)
    response = generate(h, tid)
    assert response.status_code == 200, response.text
    row = next(r for r in captured[0]["poi_snapshot"] if r["place_id"] == "bmuseum")
    assert row["duration_min"] is None and row["field_status"]["duration"] == "NOT_APPLICABLE"
    audit = audits(tid)[-1]
    assert "bmuseum" not in {p["poi_id"] for p in audit.optimizer_request["candidates"]}
    assert all(i["poi_id"] != "bmuseum" for plan in response.json()["plans"] for d in plan["days"] for i in d["items"])
