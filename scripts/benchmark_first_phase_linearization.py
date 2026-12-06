"""Compare first-phase CP-SAT linearization on paired synthetic itineraries."""
import argparse
import json
from pathlib import Path
import platform
import random
from statistics import median
import sys
from unittest.mock import patch

import ortools
from ortools.sat.python import cp_model

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from optimizer_fixtures import request_data
from ourney_travelsync.optimizer.api import optimize
from ourney_travelsync.optimizer.contracts import PlanRequest


MODES = ("default", "level_0")


def scenario(name, seed, seconds, infeasible):
    rng = random.Random(seed)
    data = request_data(count=18, days=3 if name == "multi_day" else 2)
    data.update(search_seconds=seconds, seed=seed, gap_policy={"enabled": False},
                daily_composition={}, transport_mode="drive" if name == "driving" else "walk")
    for i, candidate in enumerate(data["candidates"]):
        candidate["visit_category"] = "meal" if i >= 12 else "activity"
        candidate["activity_category"] = ("nature", "history", "entertainment")[i % 3]
        candidate["duration_min"]["value"] = rng.choice((30, 45, 60))
        candidate["group_utility"] = rng.randrange(200, 1001)
        candidate["relevance"] = {member: rng.randrange(1, 11) / 10 for member in ("u1", "u2")}
        candidate["cost_per_person"]["value"] = rng.randrange(100, 250)
    if name == "driving":
        for edge in data["edges"]:
            edge["duration_minutes"] = rng.randrange(8, 38)
            edge["walk_minutes"] = rng.randrange(6)
            edge["group_fare"] = rng.randrange(20, 60)
    day = data["days"][0]["date"]
    if name == "locked_visit":
        data["locked_items"] = [
            dict(poi_id="A", date=day, start_min=615),
            dict(poi_id="B", date=day, start_min=615 if infeasible else 780),
        ]
    elif infeasible:
        # At 200 per group visit, the budget buys exactly the minimum required
        # visit count. Every route also has a positive fare.
        for candidate in data["candidates"]:
            candidate["cost_per_person"]["value"] = 100
        data["budget_total"] = 200 * 3 * len(data["days"])
    return PlanRequest.model_validate(data)


class FirstIncumbent(cp_model.CpSolverSolutionCallback):
    def __init__(self):
        super().__init__()
        self.seconds = None
        self.objective = None

    def on_solution_callback(self):
        if self.seconds is None:
            self.seconds = self.wall_time
            self.objective = self.objective_value


def measure(request, mode):
    first = FirstIncumbent()
    solver_class = cp_model.CpSolver

    class FirstPhaseSolver(solver_class):
        def solve(self, model, solution_callback=None):
            if mode == "level_0":
                self.parameters.linearization_level = 0
            return super().solve(model, first)

    # The production code creates one solver per phase. Instrument only the
    # first instance. Both arms use the callback, the same model and phase caps.
    constructors = iter((FirstPhaseSolver,))
    with patch.object(cp_model, "CpSolver", side_effect=lambda: next(constructors, solver_class)()):
        result = optimize(request)
    phase = result.phases[0]
    return dict(
        status=result.solver_status, validation=result.validation_status,
        first_seconds=first.seconds, first_objective=first.objective,
        phase_status=phase.solver_status, phase_seconds=phase.wall_seconds,
        phase_objective=phase.objective_value, phase_bound=phase.best_bound,
        proof_seconds=phase.wall_seconds if phase.solver_status == "INFEASIBLE" else None,
        final_objectives={p.objective: p.objective_value for p in result.phases if p.objective_value is not None},
    )


def summarize(rows):
    def middle(field):
        values = [row[field] for row in rows if row[field] is not None]
        return median(values) if values else None

    return dict(
        samples=len(rows), validated=sum(row["validation"] == "PASSED" for row in rows),
        infeasibility_proofs=sum(row["proof_seconds"] is not None for row in rows),
        timeouts=sum(row["status"] == "UNKNOWN" for row in rows),
        **{field: middle(field) for field in (
            "first_seconds", "first_objective", "phase_objective", "phase_bound", "proof_seconds"
        )},
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--seconds", type=float, default=3)
    args = parser.parse_args()
    if args.repeats < 1 or not 0 < args.seconds <= 30:
        parser.error("use at least one repeat and a search budget in (0, 30]")
    rows = []
    for case in ("multi_day", "driving", "locked_visit"):
        for infeasible in (False, True):
            for seed in range(args.repeats):
                request = scenario(case, seed, args.seconds, infeasible)
                order = MODES if seed % 2 == 0 else MODES[::-1]
                for mode in order:
                    rows.append(dict(case=case, infeasible=infeasible, seed=seed, mode=mode,
                                     **measure(request, mode)))
    summary = {
        case: {
            label: {
                mode: summarize([r for r in rows if r["case"] == case and r["infeasible"] == infeasible
                                 and r["mode"] == mode])
                for mode in MODES
            }
            for infeasible, label in ((False, "feasible"), (True, "infeasible"))
        }
        for case in ("multi_day", "driving", "locked_visit")
    }
    payload = dict(python=platform.python_version(), platform=platform.platform(), ortools=ortools.__version__,
                   default_linearization=cp_model.CpSolver().parameters.linearization_level,
                   search_seconds=args.seconds, workers=1, summary=summary, rows=rows)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
