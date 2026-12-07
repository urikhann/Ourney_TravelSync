import gzip
import json
from types import SimpleNamespace

from ourney_travelsync.deployment import DATA
from app import poi_copy
from app.db import SessionLocal
from app.models import Poi
from app.poi_copy import official_detail_copy, official_name_matches, operating_copy, visitor_fields
from .test_optimizer_integration import c, ready


def visitor_copy(metadata, address, normalized=None):
    return {"fields": visitor_fields(metadata, address), **operating_copy(metadata, normalized)}


def test_display_copy_removes_only_duplicate_sentences_and_keeps_fallback():
    source = "해변 산책로가 있다.\n\n해변 산책로가 있다. 입구에 계단이 있다."
    metadata = {"description_summary": source, "description_source_url": "https://www.visitbusan.net/", "food_type": "한식"}
    copy = visitor_copy(metadata, "부산광역시 강서구 외양포로 10")
    description = copy["fields"]["description_summary"]
    assert {key: value for key, value in description.items() if key != "source_revision"} == {
        "source": source,
        "source_lang": "ko",
        "ko": "해변 산책로가 있다. 입구에 계단이 있다.",
        "en": None,
    }
    assert metadata["description_summary"] == source
    assert metadata["description_source_url"] == "https://www.visitbusan.net/"
    assert copy["fields"]["food_type"]["en"] == "Korean cuisine"
    assert copy["fields"]["address"]["en"] == "10 Oeyangpo-ro, Gangseo-gu, Busan"


def test_build_prefers_reviewed_description_keyed_to_exact_source(monkeypatch):
    source = "해변 산책로가 있다.\n\n해변 산책로가 있다. 입구에 계단이 있다."
    display_ko = "해변 산책로가 있다. 입구에 계단이 있다."
    glossary, reviewed, addresses = poi_copy._catalogue()
    descriptions = {display_ko: {"en": "There is a coastal trail and an entrance stair."}}
    monkeypatch.setattr(
        poi_copy, "_catalogue", lambda: (glossary, {**reviewed, "descriptions": descriptions}, addresses)
    )
    metadata = {"description_summary": source}
    assert visitor_fields(metadata, None, build=True)["description_summary"]["en"] == descriptions[display_ko]["en"]

    translations = "A path follows the beach. There are steps at the entrance."
    descriptions[source] = {"en": translations}
    field = visitor_fields(metadata, None, build=True)["description_summary"]
    assert (field["source"], field["ko"], field["en"]) == (source, display_ko, translations)


def test_structured_menu_copy_requires_all_terms_and_retains_partial_menu():
    partial = "아메리카노 / 확인되지 않은 영문 메뉴명"
    copy = visitor_copy({
        "description_summary": "카페로 분류되며, 확인된 메뉴에는 브루드 커피, 카푸치노, 카페 라떼 등이 있다.",
        "menu_raw": partial,
    }, None)
    assert copy["fields"]["description_summary"]["en"] == (
        "Category: Cafés. Reported menu items include Brewed coffee, Cappuccino, Caffè latte."
    )
    menu = copy["fields"]["menu_raw"]
    assert menu["en"] is None
    assert menu["parts"][0]["en"] == "Americano"
    assert menu["parts"][1]["source_lang"] == "ko"


def test_notes_keep_dates_cutoffs_and_evidence_separate():
    normalized = {"evidence": [{
        "hours_text": "매일 09:00 - 18:00", "closure_text": "기상 상황에 따라 휴관",
        "source": "tour_intro", "source_endpoint": "https://apis.data.go.kr/example",
        "fetched_at_utc": "2026-11-20T05:11:10Z",
    }]}
    copy = visitor_copy({
        "collection_status": "FOUND",
        "closed_day": "매주 월요일(월요일이 공휴일인 경우 다음날 휴관), 1월1일",
        "break_times_raw": '[{"day":"화(10/27)","breaks":["12:00 ~ 13:00 휴게시간"]}]',
        "last_order_raw": '[{"day":"화(10/27)","last_order":["17:00 접수마감"]}]',
    }, None, normalized)
    assert "closed the following day" in copy["hours_notes"]["closed_day"][0]["en"]
    assert copy["hours_notes"]["break_times_raw"][0]["en"] == "Tue (10/27): 12:00 ~ 13:00"
    assert copy["hours_notes"]["last_order_raw"][0]["en"] == "Tue (10/27): Registration closes at 17:00"
    report = copy["schedule_reports"][0]
    assert report["hours"]["en"] == "Every day: 09:00 - 18:00"
    assert report["closure"]["en"] is None and report["closure"]["source_lang"] == "ko"
    assert report["observed_at"] == normalized["evidence"][0]["fetched_at_utc"]
    assert report["source_url"] == normalized["evidence"][0]["source_endpoint"]


def test_ambiguous_legacy_evidence_is_not_shown_as_venue_hours():
    copy = visitor_copy({"collection_status": "AMBIGUOUS", "closed_day": "매주 월요일"}, None)
    assert copy["hours_notes"] == {}


def test_reported_ranges_retain_day_group_break_and_last_order():
    source = "월요일~토요일 11:00~21:00 (휴게시간 15:00~17:00, 마지막 주문 20:30)"
    note = visitor_copy({"operating_hours_raw": source}, None)["hours_notes"]["operating_hours_raw"][0]
    assert note["source"] == source
    assert note["en"] == "Monday–Saturday 11:00~21:00 (Break 15:00~17:00, Last order 20:30)"


def test_manual_copy_preserves_source_name_and_seasonal_hours():
    name = "온천천"
    fields = visitor_fields({}, None, poi_id="kakao:14076597", name=name, name_ko=name)
    assert fields["name"]["en"] == "Oncheoncheon Stream"
    assert fields["name"]["source"] == name
    assert "kakao:14076597" in official_name_matches("Oncheoncheon")

    raw = "10/26(월) ~ 10/27(화) 휴무"
    note = operating_copy({"operating_hours_raw": raw})["hours_notes"]["operating_hours_raw"][0]
    assert note["source"] == raw
    assert note["en"] == "Closed October 26 (Mon) through October 27 (Tue)"


def test_curated_copy_requires_matching_poi_text_and_provenance():
    with gzip.open(DATA / "enrichment_v4_manifest.json.gz", "rt", encoding="utf-8") as stream:
        metadata = json.load(stream)["payload"]["metadata"]["tour:129156"]

    def localized(poi_id, meta, name="가덕도 등대"):
        return visitor_fields(meta, None, poi_id=poi_id, name=name, name_ko=name)

    reviewed = localized("tour:129156", metadata)
    assert reviewed["name"]["en"] == "Gadeokdo Lighthouse"
    assert reviewed["name"]["source"] == "가덕도 등대"
    description = reviewed["description_summary"]
    assert "September 16, 2003" in description["en"]
    other_poi = localized("tour:other", metadata)
    assert other_poi["name"]["en"] is None and other_poi["description_summary"]["en"] is None
    assert localized("tour:129156", metadata, name="다른 등대")["name"]["en"] is None

    for changed in (
        {**metadata, "description_summary": "개방 여부는 전화로 확인하세요."},
        {**metadata, "description_source_url": "https://example.com/revised"},
    ):
        revised = localized("tour:129156", changed)["description_summary"]
        assert revised["source_revision"] != description["source_revision"]
        assert revised["source"] == changed["description_summary"]
        assert revised["en"] is None


def test_planning_search_matches_current_official_name_and_original_korean():
    headers, trip_id, rec = ready(individual_method="feature_mean")
    key = ("kakao:7913306", rec["dataset_version"])
    with SessionLocal() as db:
        db.add(Poi(id=key[0], dataset_version=key[1], name="해운대해수욕장", name_ko="해운대해수욕장",
                   lat=35.1586, lng=129.1604, features={"nature": 1}))
        db.commit()

    def search(term):
        response = c.get(f"/trips/{trip_id}/planning-places", params={"q": term}, headers=headers)
        assert response.status_code == 200
        return response.json()

    try:
        matches = search("Haeundae Beach")
        assert any(row["id"] == key[0] and row["visitor_copy"]["fields"]["name"]["en"] == "Haeundae Beach"
                   for row in matches)
        assert any(row["id"] == key[0] for row in search("해운대해수욕장"))
        with SessionLocal() as db:
            db.get(Poi, key).name = "변경된 해변 이름"
            db.commit()
        assert all(row["id"] != key[0] for row in search("Haeundae Beach"))
    finally:
        with SessionLocal() as db:
            db.delete(db.get(Poi, key))
            db.commit()


def test_english_provider_copy_preserves_catalogue_text_and_keeps_event_hours_separate():
    poi_id = "kakao:8202423"
    name = "광안리해수욕장"
    with gzip.open(DATA / "enrichment_v4_manifest.json.gz", "rt", encoding="utf-8") as stream:
        metadata = json.load(stream)["payload"]["metadata"][poi_id]
    fields = visitor_fields(metadata, None, poi_id=poi_id, name=name, name_ko=name)
    assert fields["name"]["en"] == "Gwangalli Beach"
    assert fields["name"]["source"] == name
    assert poi_id in official_name_matches("Gwangalli Beach")
    description = fields["description_summary"]
    assert description["en"].startswith("Gwangalli offers a spectacular view at night.\n\n")
    assert description["source"] == metadata["description_summary"]
    assert description["english_source"]["source_id"] == "377"
    reports = official_detail_copy(SimpleNamespace(id=poi_id, name=name), fields)
    event = next(row for row in reports if row["source_id"] == "1769" and row["field"] == "description")
    assert event["copy"]["source"].startswith("Gwangalli M Drone Light Show")
    assert operating_copy({}) == {"hours_notes": {}, "schedule_reports": []}
    changed = visitor_fields({**metadata, "description_summary": "변경된 안내입니다."}, None,
                             poi_id=poi_id, name=name, name_ko=name)
    assert changed["description_summary"]["en"] is None
