"""Place details and the availability check for one place."""
from datetime import date, datetime
from zoneinfo import ZoneInfo
from ourney_travelsync.operating_schedules import load_normalized, day_windows, hhmm, load_versioned_weekly
from ourney_travelsync.tourism_policy import is_lodging

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import config, services
from ..db import get_db
from ..import_places import active_version
from ..models import Poi, PoiHours, User
from ..places import place_dict
from ..poi_copy import official_detail_copy, operating_copy
from .auth import current_user

router = APIRouter(tags=["places"])
DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]
WEEK = [1, 2, 3, 4, 5, 6, 0]  # Mon … Sun


def _find(db: Session, poi_id: str, version: str | None) -> Poi:
    p = db.get(Poi, (poi_id, version or active_version(db)))
    if not p:
        raise HTTPException(404, "place_not_found")
    return p


@router.get("/pois/{poi_id}")
def get_poi(poi_id: str, version: str | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """One place. `version` = the dataset version of a run (default: the ACTIVE one)."""
    p = _find(db, poi_id, version)
    weekly = {h.dow: h for h in db.scalars(select(PoiHours).where(PoiHours.poi_id == poi_id))}
    frozen = load_versioned_weekly(db.connection(), p.dataset_version, [poi_id])
    if frozen is not None:
        from types import SimpleNamespace
        weekly = {h["dow"]: SimpleNamespace(**h) for h in frozen.get(poi_id, [])}
    # Monday first. A day missing from a known week = closed that day. No rows at all = hours unknown -> [].
    hours = [{"day": DAYS[d], "open": weekly[d].open if d in weekly else None,
              "close": weekly[d].close if d in weekly else None} for d in WEEK] if weekly else []
    normalized = load_normalized(db.connection(), p.dataset_version, [poi_id]).get(poi_id)
    place = place_dict(p)
    effective_status = place["field_status"]
    if normalized and day_windows(normalized, datetime.now(ZoneInfo("Asia/Seoul")).date()) is not None:
        hours = []
        for d in WEEK:
            windows = normalized["schedule"]["weekly"][str(d)]
            if windows is None:
                hours.append({"day": DAYS[d], "open": None, "close": None, "status": "UNKNOWN"})
                continue
            hours.extend([{"day": DAYS[d], "open": hhmm(start), "close": hhmm(end)} for start, end in windows]
                         or [{"day": DAYS[d], "open": None, "close": None}])
        effective_status = {**effective_status, "hours": "ESTIMATED" if normalized["schedule"].get("schema_version") == "provisional-hours-1.0" else "KNOWN",
                            "closed_days": "ESTIMATED" if normalized["schedule"].get("schema_version") == "provisional-hours-1.0" else "KNOWN",
                            "hours_batch": normalized["batch_id"]}
    if normalized and normalized["schedule"].get("schema_version") == "provisional-hours-1.0":
        effective_status = {**effective_status, "hours_review_required": True}
        if day_windows(normalized, datetime.now(ZoneInfo("Asia/Seoul")).date()) is None:
            hours = []
            effective_status = {**effective_status, "hours": "UNKNOWN", "closed_days": "UNKNOWN"}
    address = p.road_address or p.address
    visitor_copy = place["visitor_copy"]
    return {**place, "provisional_schedule": normalized["schedule"] if normalized and normalized["schedule"].get("schema_version") == "provisional-hours-1.0" else None, "field_status": effective_status, "name_ko": p.name_ko, "city": p.city, "address": address,
            "visitor_copy": {**visitor_copy, **operating_copy(place["enriched_metadata"], normalized),
                             "official_reports": official_detail_copy(p, visitor_copy["fields"])},
            "phone": p.phone or None, "tags": p.tags, "feature_rules": p.feature_rules, "source": p.source,
            "dataset_version": p.dataset_version, "closed_on_public_holidays": p.closed_on_public_holidays,
            "hours": hours}


async def poi_availability(poi_id: str, day: date = Query(alias="date"), start: str = "14:00",
                           duration_min: int | None = None, version: str | None = None, user: User = Depends(current_user),
                           db: Session = Depends(get_db)):
    p = _find(db, poi_id, version)
    if is_lodging(p):
        raise HTTPException(422, "lodging_visit_not_applicable")
    res = await services.check_availability({"checks": [{"poi_id": poi_id, "date": day.isoformat(), "start": start,
                                                          'dataset_version': p.dataset_version,
                                                          "duration_min": duration_min if duration_min is not None else place_dict(p)["duration_min"]}]})
    return res["results"][0]


# Only registered when the availability checker is switched on (see config.FEATURE_AVAILABILITY).
if config.FEATURE_AVAILABILITY:
    router.get("/pois/{poi_id}/availability")(poi_availability)
