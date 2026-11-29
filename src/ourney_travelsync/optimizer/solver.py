"""CP-SAT construction/extraction. Raw solutions are private until E3 passes."""
from dataclasses import dataclass
from time import monotonic

from ortools.sat.python import cp_model

from .contracts import DayPlan, Eligibility, Phase, PlanRequest, Visit
from .eligibility import common_bounds, usable_cost
from .meals import breakfast_slot_windows, breakfast_status, effective_meals
from ..place_identity import candidate_identity


@dataclass(frozen=True)
class RawSolution:
    status: str
    days: tuple[DayPlan, ...] = ()
    phases: tuple[Phase, ...] = ()


def solve_prepared(req: PlanRequest, eligibility: tuple[Eligibility, ...]) -> RawSolution:
    """Internal entry point: eligibility must be derived from this same snapshot."""
    if req.search_seconds == 0:
        return RawSolution("UNKNOWN")
    model = cp_model.CpModel()
    bounds = common_bounds(req)
    if len(bounds) != len(req.days):
        return RawSolution("INFEASIBLE")
    eligible = {e.poi_id: e for e in eligibility}
    pois = {p.poi_id: p for p in sorted(req.candidates, key=lambda p: p.poi_id)
            if p.poi_id in eligible and eligible[p.poi_id].schedule_eligible}
    edges = {(e.date, e.origin, e.destination): e for e in req.edges
             if e.usable or (req.provisional and e.draft_usable)}
    visits, times, day_arcs = {}, {}, {}
    total_cost = []
    meal_preferences = []
    breakfast_assignments = {}
    optional_breakfast = []
    optional_evening = []
    for day in sorted(req.days, key=lambda d: d.date):
        nodes = [day.start_point, *pois, day.end_point]
        end = len(nodes) - 1
        bound = bounds[day.date]
        starts = {0: model.new_constant(day.start_min),
                  end: model.new_int_var(day.start_min, bound.end_min, f"end_{day.date}")}
        circuit = [(end, 0, model.new_constant(1))]
        arcs = {}
        for i, pid in enumerate(pois, 1):
            y = model.new_bool_var(f"visit_{day.date}_{pid}")
            visits[day.date, pid] = y
            total_cost.append(len(req.members) * (pois[pid].cost_per_person.value if usable_cost(pois[pid].cost_per_person) else 0) * y)
            starts[i] = model.new_int_var(day.start_min, day.end_min, f"time_{day.date}_{pid}")
            times[day.date, pid] = starts[i]
            for k, rest in enumerate(day.breaks):
                before = model.new_bool_var(f"before_break_{day.date}_{pid}_{k}")
                model.add(starts[i] + pois[pid].duration_min.value <= rest.start_min).only_enforce_if([y, before])
                model.add(starts[i] >= rest.end_min).only_enforce_if([y, before.Not()])
            circuit.append((i, i, y.Not()))
            windows = eligible[pid].windows.get(day.date, ())
            choices = []
            for k, w in enumerate(windows):
                chosen = model.new_bool_var(f"window_{day.date}_{pid}_{k}")
                model.add(starts[i] >= w.start_min).only_enforce_if(chosen)
                model.add(starts[i] + pois[pid].duration_min.value <= w.end_min).only_enforce_if(chosen)
                choices.append(chosen)
            model.add(sum(choices) == y)
        model.add(sum(visits[day.date, pid] for pid in pois) >= 1)
        composition = req.daily_composition
        if composition is not None:
            evening_ids = [pid for pid, p in pois.items() if p.visit_category == "evening"]
            locked_evening = {l.poi_id for l in req.locked_items if l.date == day.date and l.poi_id in evening_ids}
            if composition.evening_enabled:
                # Automatic choice is optional and capped at one per day. Keep
                # previously explicit multi-place choices rather than dropping locks.
                model.add(sum(visits[day.date, pid] for pid in evening_ids) <= max(1, len(locked_evening)))
                optional_evening.extend(visits[day.date, pid] for pid in evening_ids if pid not in locked_evening)
            cafe_ids = [pid for pid,p in pois.items() if p.visit_category == "cafe"]
            meal_ids = [pid for pid,p in pois.items() if p.visit_category == "meal"]
            activity_ids = [pid for pid,p in pois.items() if p.visit_category == "activity"]
            model.add(sum(visits[day.date,pid] for pid in cafe_ids) <= composition.max_cafes)
            meal_count = sum(visits[day.date,pid] for pid in meal_ids)
            model.add(meal_count <= composition.max_meals)
            model.add(sum(visits[day.date,pid] for pid in activity_ids) >= composition.min_activities)
            covered = []
            for category in sorted({pois[pid].activity_category for pid in activity_ids}):
                z = model.new_bool_var(f"activity_category_{day.date}_{category}")
                model.add_max_equality(z, [visits[day.date,pid] for pid in activity_ids
                                          if pois[pid].activity_category == category])
                covered.append(z)
            model.add(sum(covered) >= composition.min_activity_categories)
            meals = effective_meals(day, composition)
            assigned = {k: [] for k in range(len(meals))}
            cafe_meals = []
            breakfast_cafes = cafe_ids if any(w.name == "breakfast" for w in meals) else []
            for pid in [*meal_ids, *breakfast_cafes]:
                choices = []
                for k,w in enumerate(meals):
                    if pois[pid].visit_category == "cafe" and w.name != "breakfast":
                        continue
                    windows = (breakfast_slot_windows(pois[pid], day.date, w.require_verified)
                               if w.name == "breakfast" else None)
                    if windows == ():
                        continue
                    z = model.new_bool_var(f"meal_{day.date}_{pid}_{w.name}")
                    if windows is not None:
                        breakfast_assignments[day.date, pid] = z
                        if not w.require_verified:
                            optional_breakfast.append(z)
                        serving_choices = []
                        for n, interval in enumerate(windows):
                            serving = model.new_bool_var(f"breakfast_hours_{day.date}_{pid}_{n}")
                            model.add(times[day.date,pid] >= interval.start_min).only_enforce_if(serving)
                            model.add(times[day.date,pid] + pois[pid].duration_min.value <= interval.end_min).only_enforce_if(serving)
                            serving_choices.append(serving)
                        model.add(sum(serving_choices) == z)
                    model.add(times[day.date,pid] >= w.start_min).only_enforce_if(z)
                    model.add(times[day.date,pid] + pois[pid].duration_min.value <= w.end_min).only_enforce_if(z)
                    if w.fixed_start_min is not None:
                        model.add(times[day.date,pid] == w.fixed_start_min).only_enforce_if(z)
                    if w.preferred_start_min is not None:
                        deviation = model.new_int_var(0, 1440, f"preference_{day.date}_{pid}_{w.name}")
                        delta = model.new_int_var(0, 1440, f"delta_{day.date}_{pid}_{w.name}")
                        model.add_abs_equality(delta, times[day.date,pid] - w.preferred_start_min)
                        model.add(deviation == delta).only_enforce_if(z)
                        model.add(deviation == 0).only_enforce_if(z.Not())
                        meal_preferences.append(deviation)
                    choices.append(z)
                    assigned[k].append(z)
                if pois[pid].visit_category == "cafe":
                    model.add(sum(choices) <= visits[day.date,pid])
                    cafe_meals.extend(choices)
                else:
                    model.add(sum(choices) == visits[day.date,pid])
            if cafe_meals:
                model.add(meal_count + sum(cafe_meals) <= composition.max_meals)
            for k, choices in assigned.items():
                model.add(sum(choices) <= 1)
                if meals[k].required:
                    model.add(sum(choices) >= 1)

        for i in range(end):
            for j in range(1, end + 1):
                if i == j:
                    continue
                if (req.daily_composition is not None and req.daily_composition.separate_food_drink
                        and i != 0 and j != end
                        and pois[nodes[i]].visit_category in ("meal", "cafe")
                        and pois[nodes[j]].visit_category in ("meal", "cafe")):
                    continue  # an activity must separate food/drink stops
                edge = edges.get((day.date, nodes[i], nodes[j]))
                if edge is None:
                    continue  # no fabricated zero-time arc
                if req.max_leg_minutes is not None and edge.duration_minutes > req.max_leg_minutes:
                    continue
                a = model.new_bool_var(f"arc_{day.date}_{i}_{j}")
                circuit.append((i, j, a))
                arcs[i, j] = (a, edge)
                total_cost.append(edge.group_fare * a)
                stay = 0 if i == 0 else pois[nodes[i]].duration_min.value
                model.add(starts[j] >= starts[i] + stay + edge.duration_minutes).only_enforce_if(a)
                for k, rest in enumerate(day.breaks):
                    before = model.new_bool_var(f"travel_before_break_{day.date}_{i}_{j}_{k}")
                    model.add(starts[i] + stay + edge.duration_minutes <= rest.start_min).only_enforce_if([a, before])
                    model.add(starts[i] + stay >= rest.end_min).only_enforce_if([a, before.Not()])
        model.add_circuit(circuit)
        if req.max_total_walk_minutes is not None:
            model.add(sum(a * e.walk_minutes for a, e in arcs.values()) <= req.max_total_walk_minutes)
        day_arcs[day.date] = (nodes, arcs)
    for pid in pois:
        model.add(sum(visits[day.date, pid] for day in req.days) <= 1)
    identities = {}
    for pid, candidate in pois.items():
        identities.setdefault(candidate_identity(candidate), []).append(pid)
    for aliases in identities.values():
        if len(aliases) > 1:
            model.add(sum(visits[day.date, pid] for day in req.days for pid in aliases) <= 1)
    if req.enforce_cost:
        model.add(sum(total_cost) <= req.budget_total)
    for lock in req.locked_items:
        if lock.poi_id not in pois:
            return RawSolution("INFEASIBLE")
        model.add(visits[lock.date, lock.poi_id] == 1)
        if lock.start_min is not None:
            model.add(times[lock.date, lock.poi_id] == lock.start_min)
    if req.gap_target:
        target = req.gap_target
        choices = [visits[target.date, pid] for pid in target.candidate_ids if pid in pois]
        model.add(sum(choices) >= 1)
        for pid in target.candidate_ids:
            if pid in pois:
                chosen = visits[target.date, pid]
                model.add(times[target.date, pid] >= target.start_min).only_enforce_if(chosen)
                model.add(times[target.date, pid] + pois[pid].duration_min.value <= target.end_min).only_enforce_if(chosen)
    utility = sum(pois[pid].group_utility * y for (_, pid), y in visits.items())
    minimum = model.new_int_var(0, len(pois) * 10000, "minimum_member_relevance")
    model.add_min_equality(minimum, [sum(round(pois[pid].relevance[m.member_id] * 10000) * y
                                        for (_, pid), y in visits.items()) for m in req.members])
    travel = sum(a * e.duration_minutes for _, arcs in day_arcs.values() for a, e in arcs.values())
    # Fixed phase caps sum to the request cap. Also check an elapsed deadline so
    # CP-SAT teardown/overhead cannot buy another full search allocation.
    deadline = monotonic() + req.search_seconds
    phases, incumbent, all_optimal = [], (), True
    objectives = [("group_utility", utility, True, 0.7),
                  ("minimum_relevance", minimum, True, 0.2),
                  ("travel_minutes", travel, False, 0.1)]
    if optional_breakfast:
        # One additional breakfast outweighs any possible difference in group utility.
        bonus = 1 + sum(p.group_utility for p in pois.values())
        objectives[0] = ("breakfast_and_group_utility", utility + bonus * sum(optional_breakfast), True, 0.7)
    if optional_evening:
        bonus = 1 + sum(p.group_utility for p in pois.values())
        objectives[0] = ("optional_stops_and_group_utility",
                         utility + bonus * sum(optional_breakfast + optional_evening), True, 0.7)
    if meal_preferences:
        objectives[-1] = ("travel_minutes", travel, False, 0.05)
        objectives.append(("meal_preference", sum(meal_preferences), False, 0.05))
    if not req.optimize_travel:
        objectives = [o for o in objectives if o[0] != "travel_minutes"]
        # Reuse the full search allowance without adding a route preference.
        total_fraction = sum(o[3] for o in objectives)
        objectives = [(n, e, m, f / total_fraction) for n, e, m, f in objectives]
    if req.provisional:
        distance = sum(a * (e.straight_line_m if e.straight_line_m is not None else e.distance_m)
                       for _, arcs in day_arcs.values() for a, e in arcs.values())
        objectives = [(n, e, m, f * .8) for n, e, m, f in objectives]
        objectives.insert(2, ("haversine_distance_m", distance, False, .2))
    objectives = [(n, e, m, f * .85) for n, e, m, f in objectives]
    objectives.append(("waiting_minutes", 0, False, .15))
    if req.preferred_start_minutes:
        # Replacement-only soft objective. Hard locks and feasibility stay
        # unchanged; normal generation has no preferred starts and is identical.
        deviations = []
        for (day, pid), preferred_time in ((key, req.preferred_start_minutes[key[1]])
                                          for key in visits if key[1] in req.preferred_start_minutes):
            delta = model.new_int_var(0, 1440, f"schedule_delta_{day}_{pid}")
            active = model.new_int_var(0, 1440, f"schedule_deviation_{day}_{pid}")
            model.add_abs_equality(delta, times[day, pid] - preferred_time)
            model.add(active == delta).only_enforce_if(visits[day, pid])
            model.add(active == 0).only_enforce_if(visits[day, pid].Not())
            deviations.append(active)
        objectives = [(n, e, m, f*.4) for n, e, m, f in objectives]
        objectives.insert(0, ("schedule_deviation_minutes", sum(deviations), False, .6))
    if req.day_preference:
        from .comfort import visit_burden
        burden = sum(y * visit_burden(pois[pid], req.day_preference)
                     for (_, pid), y in visits.items())
        if req.day_preference == "less_walking":
            from .comfort import SEATED_REMOVAL_PENALTY_MINUTES
            burden += sum(a * round(e.walk_minutes * 100)
                          for _, arcs in day_arcs.values() for a, e in arcs.values())
            burden += sum(SEATED_REMOVAL_PENALTY_MINUTES * 100 * (1 - visits.get((day, pid), 0))
                          for day, ids in req.walking_retention.items() for pid in ids)
        objectives = [(n, e, m, f * .5) for n, e, m, f in objectives]
        objectives.insert(0, ("outdoor_minutes" if req.day_preference == "indoor" else "walking_burden",
                              burden, False, .5))
    for name, expression, maximize, fraction in objectives:
        if name == "waiting_minutes":
            # Add these variables only for the final phase so they cannot
            # enlarge the search for the earlier prioritized objectives.
            expression = _waiting_objective(model, req, visits, times, day_arcs, pois)
        allocated = min(req.search_seconds * fraction, max(0, deadline - monotonic()))
        if allocated <= 0:
            all_optimal = False
            break
        if maximize:
            model.maximize(expression)
        else:
            model.minimize(expression)
        if model.validate():
            phases.append(Phase(objective=name, solver_status="MODEL_INVALID", objective_value=None,
                                best_bound=None, wall_seconds=0, allocated_seconds=0))
            if not incumbent:
                return RawSolution("MODEL_INVALID", phases=tuple(phases))
            all_optimal = False
            break
        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = allocated
        solver.parameters.num_search_workers = 1
        solver.parameters.random_seed = req.seed
        started = monotonic()
        status = solver.solve(model)
        elapsed = monotonic() - started
        has_solution = status in (cp_model.OPTIMAL, cp_model.FEASIBLE)
        phases.append(Phase(objective=name, solver_status=solver.status_name(status),
                            objective_value=solver.objective_value if has_solution else None,
                            best_bound=solver.best_objective_bound if status != cp_model.MODEL_INVALID else None,
                            wall_seconds=elapsed, allocated_seconds=allocated))
        if not has_solution:
            if not incumbent:
                return RawSolution(solver.status_name(status), phases=tuple(phases))
            all_optimal = False
            break  # retain earlier solution; never read values from UNKNOWN
        incumbent = _extract(req, solver, pois, day_arcs, times, breakfast_assignments)
        all_optimal = all_optimal and status == cp_model.OPTIMAL
        model.add(expression == solver.value(expression))
        model.clear_hints()
        for index in range(len(model.proto.variables)):
            var = model.get_int_var_from_proto_index(index)
            model.add_hint(var, solver.value(var))
    if not incumbent:
        return RawSolution("UNKNOWN", phases=tuple(phases))
    return RawSolution("OPTIMAL" if all_optimal and len(phases) == len(objectives) else "FEASIBLE",
                       incumbent, tuple(phases))


def _waiting_objective(model, req, visits, times, day_arcs, pois):
    waiting = []
    for day in req.days:
        nodes, arcs = day_arcs[day.date]
        by_poi = {}
        for pid in pois:
            wait = model.new_int_var(0, 1440, f"wait_{day.date}_{pid}")
            model.add(wait == 0).only_enforce_if(visits[day.date, pid].Not())
            by_poi[pid] = wait
            waiting.append(wait)
        for (i, j), (arc, edge) in arcs.items():
            if j == len(nodes) - 1:
                continue
            wait = by_poi[nodes[j]]
            if i == 0:
                model.add(wait == 0).only_enforce_if(arc)
            else:
                model.add(wait == times[day.date, nodes[j]] - times[day.date, nodes[i]]
                          - pois[nodes[i]].duration_min.value - edge.duration_minutes).only_enforce_if(arc)
    return sum(waiting)


def _extract(req, solver, pois, day_arcs, times, breakfast_assignments):
    days = []
    for day in sorted(req.days, key=lambda d: d.date):
        nodes, arcs = day_arcs[day.date]
        successors = {i: (j, edge) for (i, j), (a, edge) in arcs.items() if solver.value(a)}
        i, depart, items, cost, travel, walk = 0, day.start_min, [], 0, 0, 0
        while True:
            j, edge = successors[i]
            arrival = depart + edge.duration_minutes
            cost += edge.group_fare
            travel += edge.duration_minutes
            walk += edge.walk_minutes
            if j == len(nodes) - 1:
                break
            p = pois[nodes[j]]
            start = solver.value(times[day.date, p.poi_id])
            depart = start + p.duration_min.value
            visit_cost = len(req.members) * (p.cost_per_person.value if usable_cost(p.cost_per_person) else 0)
            cost += visit_cost
            visit = Visit(poi_id=p.poi_id, arrival_min=arrival, start_min=start,
                          departure_min=depart, travel_minutes=edge.duration_minutes,
                          stay_minutes=p.duration_min.value, visit_cost=visit_cost)
            assignment = breakfast_assignments.get((day.date, p.poi_id))
            if assignment is not None and solver.value(assignment):
                visit = visit.model_copy(update={"breakfast_status": breakfast_status(p, day.date, visit)})
            items.append(visit)
            i = j
        days.append(DayPlan(date=day.date, start_point=day.start_point, end_point=day.end_point,
                            start_min=day.start_min, items=tuple(items), end_arrival_min=arrival,
                            return_travel_minutes=edge.duration_minutes, total_cost=cost,
                            travel_minutes=travel, walk_minutes=walk))
    return tuple(days)
