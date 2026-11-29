import pytest

pytest.importorskip("pydantic")
pytest.importorskip("ortools")

from optimizer_fixtures import prepared, request_data
from ourney_travelsync.optimizer.solver import solve_prepared
from ourney_travelsync.optimizer.comfort import (day_burden, is_seated_stop, visit_burden,
    with_walking_retention, walking_evidence, SEATED_REMOVAL_PENALTY_MINUTES)


@pytest.mark.parametrize("preference", ["indoor", "less_walking"])
def test_day_preference_beats_utility_and_keeps_locks(preference):
    data = request_data(5)
    data["day_preference"] = preference
    data["gap_policy"] = {"enabled": False}
    for p in data["candidates"]:
        p.update(indoor=p["poi_id"] in ("D", "E"), walking_level=0 if p["poi_id"] in ("D", "E") else 1)
    # A is protected; both B and C can be dropped across the day.
    data["locked_items"] = [dict(poi_id="A", date=data["days"][0]["date"], start_min=600)]
    result = solve_prepared(*prepared(data))
    assert result.status == "OPTIMAL"
    ids = {v.poi_id for v in result.days[0].items}
    assert "A" in ids and not {"B", "C"}.intersection(ids)
    if preference == "indoor":
        assert {"D", "E"} <= ids
    assert result.phases[0].objective == ("outdoor_minutes" if preference == "indoor" else "walking_burden")
    req, _ = prepared(data)
    assert day_burden(req, result.days[0], preference) == result.phases[0].objective_value


def test_unknown_indoor_status_does_not_count_as_shelter():
    data = request_data(2)
    data["day_preference"] = "indoor"
    data["candidates"][1]["indoor"] = True
    result = solve_prepared(*prepared(data))
    assert [v.poi_id for v in result.days[0].items] == ["B"]


def test_walking_preference_counts_route_legs_including_return():
    data = request_data(2)
    data["day_preference"] = "less_walking"
    for p in data["candidates"]:
        p["walking_level"] = 0
    for edge in data["edges"]:
        edge["walk_minutes"] = 20 if edge["origin"] == "A" else 1
    result = solve_prepared(*prepared(data))
    # A has higher relevance utility, but returning from A entails more walking.
    assert [v.poi_id for v in result.days[0].items] == ["B"]
    assert result.days[0].walk_minutes == 2
    assert result.phases[0].objective_value == 200


def test_less_walking_keeps_seated_meal_and_pocha_while_removing_heavy_activity():
    data = request_data(3)
    data["gap_policy"] = {"enabled": False}
    for edge in data["edges"]:
        edge["walk_minutes"] = 0  # Driving must not turn deleting a seated stop into walking savings.
    data["candidates"][0].update(walking_level=1)
    data["candidates"][1].update(visit_category="meal", walking_level=0.1)
    data["candidates"][2].update(visit_category="evening", walking_level=0.1)
    req, eligible = prepared(data)
    original = solve_prepared(req, eligible)
    assert original.status == "OPTIMAL"
    assert {v.poi_id for v in original.days[0].items} == {"A", "B", "C"}
    req = with_walking_retention(req.model_copy(update={"day_preference": "less_walking"}), original.days)
    result = solve_prepared(req, eligible)
    assert result.status == "OPTIMAL"
    assert {v.poi_id for v in result.days[0].items} == {"B", "C"}
    assert set(req.walking_retention[req.days[0].date]) == {"B", "C"}
    assert day_burden(req, result.days[0], "less_walking") < day_burden(req, original.days[0], "less_walking")
    assert result.phases[0].objective_value == day_burden(req, result.days[0], "less_walking")


@pytest.mark.parametrize("detour_walk,retained", [(1, True), (20, False)])
def test_seated_stop_only_dropped_when_walking_benefit_outweighs_retention(detour_walk, retained):
    data = request_data(2)
    data["gap_policy"] = {"enabled": False}
    data["candidates"][0]["walking_level"] = 0
    data["candidates"][1].update(visit_category="evening", walking_level=0.1)
    for edge in data["edges"]:
        edge["walk_minutes"] = detour_walk if "B" in (edge["origin"], edge["destination"]) else 1
    req, eligible = prepared(data)
    original = solve_prepared(req, eligible)
    assert original.status == "OPTIMAL"
    assert {v.poi_id for v in original.days[0].items} == {"A", "B"}
    req = with_walking_retention(req.model_copy(update={"day_preference": "less_walking"}), original.days)
    result = solve_prepared(req, eligible)
    assert result.status == "OPTIMAL"
    assert ("B" in {v.poi_id for v in result.days[0].items}) is retained
    evidence = walking_evidence(req, result.days[0])
    assert evidence["removed_seated_poi_ids"] == ([] if retained else ["B"])
    assert evidence["seated_removal_penalty_minutes"] == (0 if retained else SEATED_REMOVAL_PENALTY_MINUTES)
    assert result.phases[0].objective_value == day_burden(req, result.days[0], "less_walking")
    if not retained:
        assert day_burden(req, result.days[0], "less_walking") < day_burden(req, original.days[0], "less_walking")


@pytest.mark.parametrize("role,category,indoor,level,seated", [
    ("meal", "other", False, 0.1, True), ("cafe", "other", True, 0.1, True),
    ("evening", "other", False, 0.1, True), ("activity", "relax", True, 0.1, True),
    ("activity", "relax", False, 0.1, False), ("activity", "nature", False, 0.4, False),
    ("meal", "other", True, None, False), ("cafe", "other", True, 0.8, False),
])
def test_only_evidenced_low_walking_meals_or_indoor_rest_are_seated(role, category, indoor, level, seated):
    data = request_data(1)
    data["candidates"][0].update(visit_category=role, activity_category=category,
                                  indoor=indoor, walking_level=level)
    req, _ = prepared(data)
    candidate = req.candidates[0]
    assert is_seated_stop(candidate) is seated
    assert (visit_burden(candidate, "less_walking") == 0) is seated
    # Rain semantics remain independent of the seated retention policy.
    assert visit_burden(candidate, "indoor") == (0 if indoor else 60)


def test_retention_only_applies_to_selected_date_and_is_not_a_lock():
    data = request_data(2, days=2)
    data["candidates"][0].update(visit_category="evening", walking_level=0.1)
    req, eligible = prepared(data)
    original = solve_prepared(req, eligible)
    assert original.status == "OPTIMAL"
    selected = req.model_copy(update={"days": req.days[:1]})
    marked = with_walking_retention(selected, original.days)
    assert set(marked.walking_retention) == {req.days[0].date}
    assert marked.locked_items == req.locked_items


@pytest.mark.parametrize("retention", [{"2026-12-01": ["A"]}, {"2026-11-05": ["unknown"]},
                                        {"2026-11-05": ["A", "A"]}])
def test_invalid_retention_references_are_rejected(retention):
    data = request_data(1)
    data["walking_retention"] = retention
    with pytest.raises(ValueError):
        prepared(data)
