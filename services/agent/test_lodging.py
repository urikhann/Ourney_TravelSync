import json

import pytest
from sqlalchemy import create_engine, text

from tools import TripData, _catalogue_places, _place
import brain


def test_agent_catalogue_uses_detailed_lodging_metadata():
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE poi_metadata (place_id TEXT, dataset_version TEXT, metadata TEXT)"))
        connection.execute(text("INSERT INTO poi_metadata VALUES ('camp', 'v', :metadata)"),
                           {"metadata": json.dumps({"detailed_category_raw": "숙박 > 캠핑"})})
        place = _catalogue_places(connection, [dict(id="camp", name="Unobvious venue", kind="activity",
            category="레포츠", area="", indoor=False, walking_level=0.1, duration_min=60)], "v")[0]
    engine.dispose()
    assert place["tourism_excluded"] and place["duration_min"] is None
    data = TripData(None)
    data.places = {"camp": place}
    data.group = ["camp"]
    assert data.find_places()["places"] == []


def test_agent_rejects_a_lodging_proposal_before_checking_hours():
    data = TripData(None)
    data.places = {"camp": {"poi_id": "camp", "name": "Test caravan", "category": "lodging"}}
    data.days = [{"date": "2026-11-30", "items": [{"poi_id": "park", "start": "10:00", "end": "11:00"}]}]
    def forbidden(*args):
        pytest.fail("Lodging must never be checked as a timed tourist visit")
    data.check_hours = forbidden
    proposal, reason = data.validate({"date": "2026-11-30", "remove_item_ids": ["2026-11-30@10:00"],
                                     "add": [{"poi_id": "camp", "start": "10:00"}]})
    assert proposal is None and "lodging" in reason


def test_legacy_lodging_cannot_receive_a_duration_confirmation():
    class Data:
        def get_plan(self):
            return {"plan": [{"items": [{"item_id": "day@10:00", "tourism_excluded": True}]}]}
    assert brain.run_tool(Data(), "set_visit_duration", {"item_id": "day@10:00", "duration_min": 60}) == {
        "error": "lodging_visit_not_applicable"}


def test_agent_uses_bathing_category_for_three_hour_default():
    place = _place(dict(id="spa", name="허심청 호텔농심", area="", kind="activity",
                        category="여행 > 관광,명소 > 온천", indoor=None,
                        walking_level=0.1, duration_min=60))
    assert not place["tourism_excluded"]
    assert place["duration_min"] == 180
