"""Explicit day preferences; metadata estimates are not verified physical exposure."""

WALKING_POLICY = "walking-with-seated-retention-1.0"
SEATED_REMOVAL_PENALTY_MINUTES = 10


def is_seated_stop(candidate):
    """Only known low-walking food/drink or indoor rest venues qualify.

    The broad relax feature also covers parks/walks, so it is not enough alone.
    Unknown walking levels must not be treated as evidence of a seated visit.
    """
    return (candidate.walking_level is not None and candidate.walking_level <= 0.1
            and (candidate.visit_category in ("meal", "cafe", "evening")
                 or (candidate.activity_category == "relax" and candidate.indoor is True)))


def visit_burden(candidate, preference, *, duration=None):
    duration = (candidate.duration_min.value or 0) if duration is None else duration
    if preference == "indoor":
        # Unknown indoor status must not look like confirmed shelter.
        return 0 if candidate.indoor is True else duration
    if is_seated_stop(candidate):
        return 0  # Do not reward deleting a meal/drink just for its incidental walking estimate.
    level = candidate.walking_level if candidate.walking_level is not None else 1
    return round(duration * level * 100)


def day_burden(req, day, preference):
    candidates = {p.poi_id: p for p in req.candidates}
    burden = sum(visit_burden(candidates[v.poi_id], preference,
                            duration=v.stay_minutes if preference == "less_walking" else None) for v in day.items)
    if preference == "less_walking":
        burden += round(day.walk_minutes * 100)
        kept = {v.poi_id for v in day.items}
        burden += len(set(req.walking_retention.get(day.date, ())) - kept) * SEATED_REMOVAL_PENALTY_MINUTES * 100
    return burden


def walking_evidence(req, day):
    kept = {v.poi_id for v in day.items}
    removed = sorted(set(req.walking_retention.get(day.date, ())) - kept)
    penalty = len(removed) * SEATED_REMOVAL_PENALTY_MINUTES
    return dict(estimated_walking_minutes=day_burden(req, day, "less_walking") / 100 - penalty,
                removed_seated_poi_ids=removed, seated_removal_penalty_minutes=penalty)


def with_walking_retention(req, original):
    """Bind soft retention to visits actually present on the affected dates."""
    candidates = {p.poi_id: p for p in req.candidates}
    days = {d.date for d in req.days}
    retention = {d.date: tuple(v.poi_id for v in d.items
                              if v.poi_id in candidates and is_seated_stop(candidates[v.poi_id]))
                 for d in original if d.date in days}
    return req.model_copy(update={"walking_retention": retention})
