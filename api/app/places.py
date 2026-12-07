"""How a place is shown to the web app (shared by recommendations, plans and place details)."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from .features import FEATURES
from .metadata import clean_meta
from .models import Poi
from .poi_copy import poi_visitor_fields
from ourney_travelsync.visit_durations import RULE_VERSION, named_duration
from ourney_travelsync.tourism_policy import is_lodging, spa_duration


def place_dict(p: Poi) -> dict:
    lodging = is_lodging(p)
    special_duration = spa_duration(p.name, p.category, p.enriched_metadata)
    status = dict(p.field_status or {})
    if special_duration is not None:
        status.update(duration="ESTIMATED", duration_rule=RULE_VERSION,
                      duration_source="place-name-default" if named_duration(p.name) else "place-category-default")
    meta = clean_meta(p.enriched_metadata)
    return {"id": p.id, "name": p.name, "area": p.area, "kind": p.kind, "category": p.category,
            "features": [f for f in FEATURES if (p.features or {}).get(f)],
            "indoor": p.indoor, "avg_cost_krw": p.avg_cost_krw,
            "duration_min": None if lodging else special_duration or p.duration_min,
            "image_url": p.image_url or None, "place_url": p.place_url or None, "lat": p.lat, "lng": p.lng,
            "enriched_metadata": meta,
            "visitor_copy": {"fields": poi_visitor_fields(p, meta)},
            "field_status": {**status, **({"duration": "NOT_APPLICABLE",
                             "tourism": "EXCLUDED_LODGING"} if lodging else {})}}


def load_places(db: Session, version: str, ids) -> dict[str, dict]:
    ids = list(set(ids))
    if not ids:
        return {}
    rows = db.scalars(select(Poi).where(Poi.dataset_version == version, Poi.id.in_(ids)))
    return {p.id: place_dict(p) for p in rows}
