"""Authenticated Module H generation, independent E3 publication, and approval."""
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import delete, or_, select, update
from ourney_travelsync.tourism_policy import is_lodging
from sqlalchemy.orm import Session

from .. import config, services
from ..db import get_db
from ..deps import member_trip
from ..drive_planning import plan_drive, routing_snapshot, solve_checked
from ..models import Itinerary, OptimizationRun, Poi, PublicHoliday, RecommendationRun, Trip, User, Vote
from ..optimization import GenerateInput, catalogue_request, data_request, fingerprint, prepare, solver_request, state
from ..places import load_places
from ..poi_copy import official_name_matches, visitor_fields
from ..proposals import next_plan_letter, published_plan
from ..scores import to_fit
from .auth import current_user
from ourney_travelsync.optimizer.meals import effective_meals
from ourney_travelsync.optimizer.contracts import Contract, DailyComposition, Lock, MealOverride
from ourney_travelsync.optimizer.validation import validate_final
from ourney_travelsync.optimizer.eligibility import usable_cost
from ourney_travelsync.visit_durations import default_duration
from ourney_travelsync.planning_categories import is_evening_venue
from ..lock_policy import describe as protection_description, planning_configuration

router = APIRouter(tags=["itineraries"])

NAMES = {"optimized": "Optimized itinerary"}


def map_endpoints(audit: OptimizationRun, day: str) -> dict:
    """Use the displayed plan's saved endpoints, never the current form defaults."""
    configuration = audit.input.get("configuration") or {}
    saved = next((d for d in configuration.get("days") or [] if isinstance(d, dict) and d.get("date") == day), {})
    return {kind: {k: p.get(k) for k in ("label", "latitude", "longitude")} if isinstance(p, dict) else None
            for kind in ("start", "end") for p in [saved.get(f"{kind}_point")]}


def trip_dates(trip: Trip) -> list[str]:
    return [(trip.start_date + timedelta(d)).isoformat() for d in range((trip.end_date - trip.start_date).days + 1)]


def plans_view(trip: Trip, user: User, db: Session) -> dict:
    """Everything the Plan screen needs in one response."""
    # Old greedy mock rows lack a private E3 publication audit and stay hidden.
    its = db.scalars(select(Itinerary).join(OptimizationRun, OptimizationRun.itinerary_id == Itinerary.id)
                     .where(Itinerary.trip_id == trip.id, OptimizationRun.status == "PASSED",
                            Itinerary.variant == "optimized").order_by(Itinerary.id.desc())).all()
    votes = db.scalars(select(Vote).where(Vote.trip_id == trip.id)).all()
    votes = [v for v in votes if v.itinerary_id in {it.id for it in its}]
    saved = {a.itinerary_id: a for a in db.scalars(select(OptimizationRun).where(
        OptimizationRun.trip_id == trip.id, OptimizationRun.itinerary_id.in_([it.id for it in its])))}
    from ..replacements import current_time
    protection = {it.id: protection_description(it, saved[it.id], db, current_time()) for it in its}
    current = state(db, trip.id)
    current.pop("recommendation_run_id")  # an independent comparison run does not change member constraints
    runs = {run.id: run for run in db.scalars(select(RecommendationRun).where(
        RecommendationRun.id.in_({it.run_id for it in its})))} if its else {}
    versions = {it.id: saved[it.id].optimizer_request.get("dataset_version") or it.stats.get("dataset_version")
                or runs[it.run_id].dataset_version for it in its}
    catalogues = {version: load_places(db, version,
        {i["poi_id"] for it in its if versions[it.id] == version for d in it.days for i in d["items"]})
        for version in set(versions.values()) if version}
    fit_by_plan = {}
    for it in its:
        recommendation = runs[it.run_id].response
        candidates = saved[it.id].input.get("candidate_retrieval") or recommendation
        scale = recommendation.get("score_scale", "0-1")
        fit_by_plan[it.id] = {r["poi_id"]: to_fit(r.get("mean_score"), scale) for r in candidates.get("group", [])}
    count = {it.id: sum(1 for v in votes if v.itinerary_id == it.id) for it in its}
    members = len(trip.members)
    chosen = None
    if its and votes:
        top = max(its, key=lambda it: (count[it.id], -ord(it.letter)))
        if count[top.id] > members / 2 or len(votes) == members:  # majority, or everyone has voted
            chosen = top.id
    first, last = trip.start_date, trip.end_date
    holidays = db.scalars(select(PublicHoliday).where(PublicHoliday.day >= first, PublicHoliday.day <= last)).all()
    my_vote = next((v.itinerary_id for v in votes if v.user_id == user.id), None)
    latest = db.scalar(select(OptimizationRun).where(OptimizationRun.trip_id == trip.id)
                       .order_by(OptimizationRun.id.desc()))
    selected_plan, selected_audit = published_plan(db, trip.id)
    form_configuration = planning_configuration(selected_plan, selected_audit, latest, db, current_time())
    selection_configuration = (planning_configuration(selected_plan, selected_audit, None, db, current_time())
                               if selected_plan else form_configuration)
    rec = db.scalar(select(RecommendationRun).where(RecommendationRun.trip_id == trip.id)
                    .order_by(RecommendationRun.id.desc()))
    point_ids = {r["poi_id"] for r in rec.response.get("group", [])} if rec else set()
    if latest and rec and latest.recommendation_run_id == rec.id:
        point_ids.update(r["poi_id"] for r in latest.input.get("candidate_retrieval", {}).get("group", []))
    points = load_places(db, rec.dataset_version, point_ids) if rec else {}
    return {
        "plans": [{
            "id": it.id, "letter": it.letter, "variant": it.variant, "name": NAMES.get(it.variant, it.variant),
            "stale": {k: v for k, v in saved[it.id].input["state"].items() if k != "recommendation_run_id"} != current,
            "stats": it.stats, "lock_revision": it.stats.get("lock_revision", 0), "votes": count[it.id],
            "days": [{**d, "map_endpoints": map_endpoints(saved[it.id], d["date"]),
                      "items": [{**i, **protection[it.id][f"{d['date']}@{i['start']}"], "place": catalogues.get(versions[it.id], {}).get(i["poi_id"]), "mean_score": fit_by_plan[it.id].get(i["poi_id"])}
                                                   for i in d["items"]]} for d in it.days],
        } for it in its],
        "my_vote": my_vote, "voted": len(votes), "members": members, "chosen_id": chosen,
        "holidays": [{"date": h.day.isoformat(), "name": h.name} for h in holidays] if config.FEATURE_AVAILABILITY else [],
        "availability_checked": bool(its),
        "setup": {"dates": trip_dates(trip), "default_composition": DailyComposition(meal_overlap_min=60).model_dump(mode="json"), "is_owner": trip.created_by == user.id,
                  "planning_data_configured": bool(config.PLANNING_DATA_URL),
                  "recommendations_ready": bool(rec and rec.method == "gfar" and rec.response.get("relevance_version")),
                  "configuration": form_configuration,
                  "recommendation_run_id": rec.id if rec else None,
                  "recommendation_plan": {"base_plan_id": selected_plan.id if selected_plan else None,
                                          "configuration": selection_configuration},
                  "points": list(points.values())},
        "latest_optimization": ({"id": latest.id, "status": latest.status, "error_code": latest.error_code,
                                 "solver_status": latest.response.get("solver_status", "NOT_RUN"),
                                 "validation_status": latest.response.get("validation_status", "NOT_RUN"),
                                 "eligibility": latest.response.get("eligibility", []),
                                 "configuration": latest.input.get("configuration"),
                                 "candidate_selection": latest.input.get("candidate_retrieval", {}).get("planning_candidate_selection")}
                                if latest else None),
    }


@router.get("/trips/{trip_id}/planning-places")
def planning_places(q: str = Query(default="", max_length=120), trip: Trip = Depends(member_trip),
                    user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Search only the trip's pinned recommendation dataset, including non-top-k POIs."""
    run = db.scalar(select(RecommendationRun).where(RecommendationRun.trip_id == trip.id)
                    .order_by(RecommendationRun.id.desc()))
    if run is None:
        raise HTTPException(409, "no_recommendations_yet")
    query = select(Poi).where(Poi.dataset_version == run.dataset_version)
    term = q.strip()
    if term:
        query = query.where(or_(Poi.name.icontains(term, autoescape=True), Poi.name_ko.icontains(term, autoescape=True),
                                Poi.id.in_(official_name_matches(term))))
    rows = []
    for p in db.scalars(query.order_by(Poi.name, Poi.id)):
        if is_lodging(p):
            continue
        fields = visitor_fields({}, None, poi_id=p.id, name=p.name, name_ko=p.name_ko)
        if term and not any(term.casefold() in value.casefold() for value in (
                p.name, p.name_ko or "", fields.get("name", {}).get("en") or "")):
            continue
        rows.append({"id": p.id, "name": p.name,
                     "duration_min": default_duration(p.features, p.name, p.category, p.enriched_metadata),
                     "visitor_copy": {"fields": fields}})
        if len(rows) == 50:
            break
    return rows


class PlanningClosuresInput(Contract):
    poi_ids: tuple[Annotated[str, Field(min_length=1, max_length=64)], ...] = Field(min_length=1, max_length=60)


@router.post("/trips/{trip_id}/planning-closures")
async def planning_closures(body: PlanningClosuresInput, trip: Trip = Depends(member_trip),
                            db: Session = Depends(get_db)) -> dict[str, list[str]]:
    """Read the planner's dated operating facts without fetching road legs."""
    run = db.scalar(select(RecommendationRun).where(RecommendationRun.trip_id == trip.id)
                    .order_by(RecommendationRun.id.desc()))
    if run is None:
        raise HTTPException(409, "no_recommendations_yet")
    days = trip_dates(trip)
    _, _, snapshot, _ = await routing_snapshot({
        "schema_version": "planning-data-1.0",
        "dataset_version": run.dataset_version,
        "transport_mode": "drive",
        "pois": [{"poi_id": pid} for pid in dict.fromkeys(body.poi_ids)],
        "days": [{"date": day} for day in days],
    }, [], {}, 0)
    # Match itinerary generation: enforce known and usable provisional closures.
    return {
        place.poi_id: [day.isoformat() for day, op in sorted(place.operations.items())
                       if day.isoformat() in days and (op.closed.known or op.closed.provisional_hours)
                       and op.closed.value is True]
        for place in snapshot.pois
        if place.poi_id in body.poi_ids
    }


@router.get("/trips/{trip_id}/evening-choices")
def evening_choices(q: str = Query(default="", max_length=120), trip: Trip = Depends(member_trip),
                    db: Session = Depends(get_db)):
    """Optional catalogue choices only; no route calls or plan changes."""
    run = db.scalar(select(RecommendationRun).where(RecommendationRun.trip_id == trip.id)
                    .order_by(RecommendationRun.id.desc()))
    if run is None:
        raise HTTPException(409, "no_recommendations_yet")
    banned = {pid for m in trip.members for pid in (m.exclusions or {}).get("poi_ids", [])}
    tags = {tag for m in trip.members for tag in (m.exclusions or {}).get("tags", [])}
    if "alcohol" in tags:
        return []
    query = select(Poi).where(Poi.dataset_version == run.dataset_version).order_by(Poi.name, Poi.id)
    if q.strip():
        query = query.where(Poi.name.icontains(q.strip(), autoescape=True))
    choices = []
    for p in db.scalars(query):
        if is_lodging(p) or p.id in banned or tags.intersection(p.tags or ()) or not is_evening_venue(
                {"category_name": p.category, "tags": p.tags}):
            continue
        choices.append(dict(id=p.id, name=p.name, category=p.category, duration_min=60,
                            hours_verified=(p.field_status or {}).get("hours") == "KNOWN"))
        if len(choices) >= 20:
            break
    return choices


def visit_availability(candidate, day, visit, enforce=True):
    op = candidate.operations.get(day)
    if not enforce or op is None or not op.openings.known or not op.closed.known:
        return {"available": None}
    return {"available": not op.closed.value and any(
        w.start_min <= visit.start_min and visit.departure_min <= w.end_min for w in op.openings.value)}


@router.post("/trips/{trip_id}/itineraries/generate")
async def generate(body: GenerateInput, trip: Trip = Depends(member_trip), user: User = Depends(current_user),
                   db: Session = Depends(get_db)):
    return await _generate(body, trip, user, db)


class RecommendationPlanInput(Contract):
    configuration: GenerateInput
    recommendation_run_id: int
    base_plan_id: int | None
    selected_poi_ids: tuple[str, ...] = Field(min_length=1, max_length=60)


@router.post("/trips/{trip_id}/itineraries/from-recommendations")
async def generate_from_recommendations(selection: RecommendationPlanInput, trip: Trip = Depends(member_trip),
                                        user: User = Depends(current_user), db: Session = Depends(get_db)):
    return await _generate(selection.configuration, trip, user, db, selection=selection)


class MealProposalInput(Contract):
    configuration: GenerateInput
    change: MealOverride


@router.post("/trips/{trip_id}/itineraries/meal-proposals")
async def propose_meal_change(body: MealProposalInput, trip: Trip = Depends(member_trip),
                              user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Authorize a meal change, re-optimize, and return a preview without publishing."""
    if trip.created_by != user.id:
        raise HTTPException(403, "optimizer_owner_required")
    raw = body.configuration.model_dump(mode="json")
    changes = body.configuration.daily_composition.meal_overrides
    raw["daily_composition"]["meal_overrides"] = [o.model_dump(mode="json") for o in changes
        if (o.date, o.name) != (body.change.date, body.change.name)] + [body.change.model_dump(mode="json")]
    try:
        updated = GenerateInput.model_validate(raw)
    except ValidationError as exc:
        raise HTTPException(422, detail=str(exc)) from None
    return await _generate(updated, trip, user, db, preview=True)


def recommendation_plan_base(db, trip_id):
    from ..replacements import current_time

    plan, audit = published_plan(db, trip_id)
    if plan is None:
        return None, None, []
    configuration = planning_configuration(plan, audit, None, db, current_time()) or {}
    return plan.id, plan.stats.get("lock_revision", 0), configuration.get("locked_items", [])


async def _generate(body, trip, user, db, *, preview=False, selection=None):
    if trip.created_by != user.id:
        raise HTTPException(403, "optimizer_owner_required")
    run = db.scalar(select(RecommendationRun).where(RecommendationRun.trip_id == trip.id)
                    .order_by(RecommendationRun.id.desc()))
    if not run:
        raise HTTPException(409, "no_recommendations_yet")
    if selection is not None:
        base = recommendation_plan_base(db, trip.id)
        if run.id != selection.recommendation_run_id or base[0] != selection.base_plan_id:
            raise HTTPException(409, "optimizer_inputs_changed")
        selected_ids = set(selection.selected_poi_ids)
        locks = {lock.poi_id: lock for lock in body.locked_items}
        if (len(selected_ids) != len(selection.selected_poi_ids)
                or not selected_ids <= {r["poi_id"] for r in run.response.get("group", [])}
                or not selected_ids <= locks.keys()):
            raise HTTPException(422, "optimizer_invalid_locks")
        if any(locks.get(lock["poi_id"]) != Lock.model_validate(lock) for lock in base[2]):
            raise HTTPException(409, "optimizer_inputs_changed")
    current = state(db, trip.id)
    try:
        prepare(trip, run, body, db, current, preflight_only=True)
    except (ValidationError, ValueError, TypeError, KeyError):
        raise HTTPException(409, "optimizer_recommendation_data_missing") from None
    audit = OptimizationRun(trip_id=trip.id, recommendation_run_id=run.id, requested_by=user.id,
                            input={"configuration": body.model_dump(mode="json"), "state": current})
    db.add(audit)
    db.commit()
    audit_id, trip_id, user_id, run_id = audit.id, trip.id, user.id, run.id
    try:
        retrieval_request = catalogue_request(run, body, db)
        try:
            retrieved = await services.planning_candidates(retrieval_request)
        except HTTPException as exc:
            if selection is not None and exc.detail == "planning_candidates_error_422":
                raise HTTPException(409, "optimizer_recommendation_selection_unfit") from exc
            raise
        if (retrieved.get("dataset_version") != run.dataset_version
                or retrieved.get("feature_schema_version") != run.feature_schema_version
                or retrieved.get("score_scale") != run.response.get("score_scale")
                or not retrieved.get("planning_candidate_selection")):
            raise HTTPException(502, "planning_candidates_invalid_response")
        audit.input = {**audit.input, "candidate_retrieval": retrieved}
        db.commit()
        if not retrieved.get("group"):
            raise HTTPException(409, "optimizer_insufficient_candidates")
        try:
            group_ids = {r["poi_id"] for r in retrieved["group"]}
            selected = retrieved["planning_candidate_selection"]["day_candidate_ids"]
            if (set(selected) != {d.date.isoformat() for d in body.days}
                    or set(pid for ids in selected.values() for pid in ids) != group_ids
                    or any(set(r.get("candidate_dates", [])) != {d for d, ids in selected.items() if r["poi_id"] in ids}
                           for r in retrieved["group"])):
                raise ValueError("invalid day candidate membership")
            prepared = prepare(trip, run, body, db, current, recommendation=retrieved)
        except (ValidationError, ValueError, TypeError, KeyError):
            raise HTTPException(502, "planning_candidates_invalid_response") from None
        context = data_request(run, audit_id, body, prepared[2], prepared[3], prepared[4],
                               retrieved["planning_candidate_selection"])
        audit.planning_data = {"request": context}
        db.commit()
        if body.transport_mode == "drive":
            req, response, result, operational = await plan_drive(run, body, prepared, context, audit, db)
        else:
            operational = await services.planning_data(context)
            audit.planning_data = {"request": context, "response": operational}
            try:
                req = solver_request(run, audit_id, body, prepared, context, operational)
            except (ValidationError, ValueError, TypeError, KeyError):
                raise HTTPException(502, "planning_data_invalid_response") from None
            audit.optimizer_request = req.model_dump(mode="json")
            db.commit()
            response, result = await solve_checked(req)
        audit.response = response
        if result.validation_status != "PASSED" or result.solver_status not in ("OPTIMAL", "FEASIBLE") or result.error_code:
            code = "optimizer_" + (result.error_code or "invalid_result").lower()
            if preview:
                raise HTTPException(409, {"code": code, "conflicts": list(result.validation_errors),
                                          "message": "Meal proposal is infeasible; saved itinerary is unchanged."})
            raise HTTPException(409, code)
        checked = validate_final(req, result.days)  # independent backend recheck, even if service says PASSED
        if not checked.passed:
            raise HTTPException(502, "optimizer_final_validation_failed")
        # Do not publish an answer for preferences, exclusions, membership,
        # availability or a recommendation run changed while the solver ran.
        db.flush()
        db.expire_all()
        db.scalar(select(Trip).where(Trip.id == trip_id).with_for_update())
        if fingerprint(state(db, trip_id)) != fingerprint(current):
            raise HTTPException(409, "optimizer_inputs_changed")
        newest = db.scalar(select(OptimizationRun.id).where(OptimizationRun.trip_id == trip_id)
                           .order_by(OptimizationRun.id.desc()).limit(1))
        if newest != audit_id:
            raise HTTPException(409, "optimizer_inputs_changed")
        audit = db.get(OptimizationRun, audit_id)
        if preview:
            audit.status = "PREVIEWED"
            db.commit()
            return {"proposal_id": audit_id, "status": "AWAITING_APPROVAL",
                    "configuration": body.model_dump(mode="json"),
                    "constraint_version": req.constraint_version,
                    "days": [d.model_dump(mode="json") for d in result.days],
                    "metrics": checked.metrics, "validation_status": "PASSED",
                    "enforcement": {"budget": req.enforce_cost, "opening_hours": req.enforce_opening_hours}}
        letter = "A"
        if selection is not None:
            if recommendation_plan_base(db, trip_id) != base:
                raise HTTPException(409, "optimizer_inputs_changed")
            letter = next_plan_letter(db, trip_id)
        else:
            # All validation occurs before any old itinerary or vote is removed.
            db.execute(update(OptimizationRun).where(OptimizationRun.trip_id == trip_id)
                       .values(itinerary_id=None))
            db.execute(delete(Vote).where(Vote.trip_id == trip_id))
            db.execute(delete(Itinerary).where(Itinerary.trip_id == trip_id))
        days = []
        locked = {l.poi_id for l in req.locked_items}
        candidate_by_id = {p.poi_id: p for p in req.candidates}
        requested_days = {day.date: day for day in req.days}
        for d in result.days:
            raw = d.model_dump(mode="json")
            raw["gaps"] = [g for g in checked.metrics["waiting_gaps"] if g["date"] == d.date.isoformat()]
            if req.daily_composition is not None:
                meals = effective_meals(requested_days[d.date], req.daily_composition)
                raw["breakfast_omitted"] = (any(m.name == "breakfast" and not m.require_verified for m in meals)
                                            and not any(v.breakfast_status for v in d.items))
                raw["evening_omitted"] = (req.daily_composition.evening_enabled
                                          and not any(candidate_by_id[v.poi_id].visit_category == "evening" for v in d.items))
            raw.update(start_label=prepared[3][d.start_point]["label"], end_label=prepared[3][d.end_point]["label"],
                       start=hhmm(d.start_min), end_arrival=hhmm(d.end_arrival_min))
            raw["items"] = [{**v.model_dump(mode="json"), "start": hhmm(v.start_min), "end": hhmm(v.departure_min),
                             "arrival": hhmm(v.arrival_min), "locked": v.poi_id in locked,
                             "lock_reason": "explicit_lock" if v.poi_id in locked else None, "moved_from": None,
                             "visit_category": candidate_by_id[v.poi_id].visit_category,
                             "activity_category": candidate_by_id[v.poi_id].activity_category,
                             "duration_source": candidate_by_id[v.poi_id].duration_min.source,
                             "duration_estimated": candidate_by_id[v.poi_id].duration_min.status == "ESTIMATED",
                             "availability": visit_availability(candidate_by_id[v.poi_id], d.date, v, req.enforce_opening_hours)} for v in d.items]
            days.append(raw)
        plan = Itinerary(trip_id=trip_id, run_id=run_id, letter=letter, variant="optimized", days=days,
                         stats={"group_fit": (None if run.response.get("score_scale") == "relative_relevance_0_1"
                                              else checked.metrics["mean_personal_fit"]),
                                "total_cost": checked.metrics["total_cost"],
                                "routing_warnings": operational.get("routing_warnings", []),
                                "budget_enforced": req.enforce_cost,
                                "opening_hours_enforced": req.enforce_opening_hours,
                                "cost_unknown_count": sum(not usable_cost(candidate_by_id[v.poi_id].cost_per_person)
                                                          for d in result.days for v in d.items),
                                "daily_composition": req.daily_composition.model_dump(mode="json") if req.daily_composition else None,
                                "budget_total": req.budget_total, "transport_mode": req.transport_mode,
                                "travel_minutes": checked.metrics["travel_minutes"],
                                "waiting_minutes": checked.metrics["waiting_minutes"],
                                "walking_km_per_day": None, "solver_status": result.solver_status,
                                "validation_status": "PASSED", "optimization_run_id": audit_id,
                                "dataset_version": req.dataset_version, "routing_version": req.routing_version,
                                "operating_snapshot_id": req.operating_snapshot_id,
                                "objective_values": [p.model_dump(mode="json") for p in result.phases]})
        db.add(plan)
        db.flush()
        audit.itinerary_id, audit.status = plan.id, "PASSED"
        db.commit()
        return plans_view(db.get(Trip, trip_id), db.get(User, user_id), db)
    except HTTPException as exc:
        # Keep both the previous published plan and this failed attempt's audit.
        audit = db.get(OptimizationRun, audit_id)
        audit.status, audit.error_code = "FAILED", str(exc.detail)
        db.commit()
        raise


def hhmm(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


@router.get("/trips/{trip_id}/itineraries")
def list_plans(trip: Trip = Depends(member_trip), user: User = Depends(current_user), db: Session = Depends(get_db)):
    return plans_view(trip, user, db)


class PlaceLockInput(BaseModel):
    item_id: str
    locked: bool
    expected_revision: int


@router.post("/trips/{trip_id}/itineraries/{itinerary_id}/lock")
def set_place_lock(itinerary_id: int, body: PlaceLockInput, trip: Trip = Depends(member_trip),
                   user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Edit protection metadata only; the saved schedule and group votes stay intact."""
    from ..place_locks import set_lock
    set_lock(db, trip, user.id, itinerary_id, body.item_id, body.locked, body.expected_revision)
    return plans_view(trip, user, db)


@router.post("/itineraries/{itinerary_id}/vote")
def vote(itinerary_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    it = db.get(Itinerary, itinerary_id)
    trip = db.get(Trip, it.trip_id) if it else None
    if not it or not any(m.user_id == user.id for m in trip.members):
        raise HTTPException(404, "plan_not_found")
    published = db.scalar(select(OptimizationRun).where(OptimizationRun.itinerary_id == it.id,
                                                        OptimizationRun.status == "PASSED"))
    if not published or it.variant != "optimized":
        raise HTTPException(409, "optimizer_unvalidated_plan")
    current = state(db, trip.id)
    current.pop("recommendation_run_id")
    if {k: v for k, v in published.input["state"].items() if k != "recommendation_run_id"} != current:
        raise HTTPException(409, "optimizer_inputs_changed")
    v = db.scalar(select(Vote).where(Vote.trip_id == trip.id, Vote.user_id == user.id))
    if v:
        v.itinerary_id = it.id
    else:
        db.add(Vote(trip_id=trip.id, user_id=user.id, itinerary_id=it.id))
    db.commit()
    return plans_view(trip, user, db)
