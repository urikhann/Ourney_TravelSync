# TravelSync - Ourney

Different tastes, one itinerary.

This repository implements Python group recommendations, Busan POI collection and
cleaning, immutable PostgreSQL dataset/run snapshots, an authentication API/web
workflow, and an optional Streamlit viewer. E5 hybrid relevance is the default
individual scorer feeding GFAR, with transparent feature fallback. See
[E5 scoring and configuration](docs/e5_hybrid.md).
The authenticated API/web app calls the OR-Tools itinerary optimizer with an
independent E3 publication gate. Operating facts and directed driving routes come from the server-side planning
adapter. The chat assistant uses read-only tools and validated suggestions.
See [optimizer app setup](docs/optimizer_app_integration.md).
Chat replacements are [validated before voting](docs/localized_itinerary_repair.md),
using fixed-slot/local/day-only repair and atomic approval of the stored draft.

## Run the application

Development is complete. Start with the [application guide](docs/application_guide.md)
for accounts, group preferences, itinerary generation, maps and chat proposals.
Use [Docker setup](DOCKER.md) for local services or [production deployment](deploy/DEPLOY.md)
for hosting. Fresh setup requires explicit dataset installation and activation.
The default Compose release uses V4; V5 is an explicit selection. The standalone
Python loader defaults to V3. See [dataset snapshots](docs/dataset_snapshots.md).

The app supports driving itineraries, optional breakfast/evening stops, protected
visits and group-approved changes. Known hours constrain visits; unknown or
provisional hours retain warnings. Budget enforcement is outside the app's scope.
Full setup, configuration and architecture guides are indexed in [docs](docs/README.md).
For retained scripts, compatibility fixtures and local build files, see
[repository maintenance](docs/repository_maintenance.md).

## Install the Python package

Use Python 3.13 and `uv`. From the repository root:

```powershell
uv sync --locked
uv run --locked ourney-travelsync --help
uv run --locked ourney-travelsync recommend --algorithm gfar --top-k 10 --tie-seed 0
uv run --locked ourney-travelsync recommend --algorithm awm --users users.json
uv run --locked pytest -q
```

`uv sync` installs the project editable and includes development tools. For core
installation alone use `uv sync --locked --no-dev`. Run commands with the same
extras used at installation because `uv run` synchronizes the requested environment.
`pyproject.toml` is authoritative; `uv.lock` is resolver-generated. Service-specific HTTP and database dependencies are listed in each service
requirements file.

```powershell
uv sync --locked --extra ingestion --extra postgres --extra viewer
uv run --locked --extra viewer streamlit run apps/data_viewer.py
```

Extras: `ingestion` (requests/pandas/python-dotenv/SQLAlchemy), `postgres` (psycopg/python-dotenv), `viewer`
(Streamlit/pandas/PostgreSQL), `experiments` (MLflow/DVC), `semantic` (pinned
SentenceTransformer/CPU E5 support). Core requires NumPy, SciPy and
scikit-learn for legacy Method C. See [versioned metadata integration](docs/poi_metadata.md)
for sidecar imports, JOINs, preference text and historical binary replay.
Development tools are in the `dev` group. The `optimizer` extra installs OR-Tools
and Pydantic. Windows installations include timezone data for `Asia/Seoul`.

For operational E5 scoring, install `--extra semantic` and prewarm with
`ourney-travelsync e5-cache --download` before serving requests. Without an
available cache, recommendations use labeled feature-percentile fallback.
`recommend --diagnostics` reports the effective method. Use
`--individual-method feature_mean` for explicit 1-5 feature scores.

`users.json` maps user IDs to ten named preferences from 1 to 5:

```json
{"alice":{"food":4,"cafe":5,"nature":3,"history":2,"art":2,"shopping":3,"activity":3,"entertainment":3,"relax":4,"festival":1}}
```

Without `--users`, the CLI uses two example profiles. `--csv PATH` selects an
external CSV; otherwise it loads the installed official enriched v3 resource independently
of the current working directory. Python use:

```python
from ourney_travelsync import FEATURE_NAMES, load_places
from ourney_travelsync.recommenders import recommend_group

users = {"alice": dict.fromkeys(FEATURE_NAMES, 3)}
results = recommend_group(load_places(), users, top_k=10, tie_seed=0)
```

## Repository layout

```text
src/ourney_travelsync/
    cli.py, common.py, features.py, places.py, evaluation.py
    data/             enriched POI CSVs and provenance
    recommenders/     individual scoring, AWM, GFAR, candidates and ties
    ingestion/        API collection and fixed-input processing
    db/               connection, import, repositories, submissions, run adapter
    viewer.py         optional viewer implementation
apps/data_viewer.py   thin Streamlit entry point
database/            schema, explicit migrations, mapping and contracts
api/                  authentication, trips, recommendations and planning API
web/                  React application
services/             recommender, optimizer, planning-data, agent and mocks
scripts/              thin wrappers, diagnostics and wheel verification
tests/                default offline suite
integration_tests/    opt-in disposable PostgreSQL checks
docs/                 configuration and architecture guides
.github/workflows/tests.yml
```

## Data and recommendation behavior

The standalone Python loader and CLI default CSV is
`src/ourney_travelsync/data/travelsync_poi_metadata_enriched_v3.csv`: **3,570 records, 72
columns, 3,570 unique place IDs**. SHA256:
`3e35a4722b71d788d63c9ac1e4b5060c1df931a54cec739d7475389f404ec5e9`.
V3 includes descriptions for 2,252 POIs (63.1%); all 29 core columns and features
use the shared ten-feature schema.
Sources: 345 TourAPI, 106 merged and 3,119 Kakao. Its adjacent README records
provenance and the distinction between external place IDs and database UUIDs.
The enriched snapshot preserves the previous 29 core columns and adds 43 metadata
and provenance fields. Loaders retain all fields; database imports store the additions
in `enriched_metadata`. Existing package databases require migration 003 before import.
For the application database, install and activate the selected
[deployment snapshot](docs/deployment_snapshot.md), including its versioned metadata
and schedules. A standalone V3 CSV import is not a substitute for that workflow.

Feature order: `food, cafe, nature, history, art, shopping, activity,
entertainment, relax, festival`. POIs have independent binary labels, at least one
per row. Explicit `feature_mean` averages preferences over active labels on the
original 1-5 scale. Default E5 hybrid combines full-catalogue feature and semantic
percentiles with alpha=.5 and beta=1. Candidates are the union of each member's
separate top-N (default 100); hybrid values are relative relevance.

Candidate cutoffs and persisted individual rankings break ties using seeded SHA256
of stable POI identities (default seed 0). Unequal scores retain descending score
order. Candidate output rows use the identity order, making fixed-seed results
independent of CSV ordering. AWM/GFAR themselves break ties by supplied input order;
the standard pipeline supplies the seeded order.

AWM comparison mode uses feature mean and vetoes below 2.0, then ranks by mean.
Raw semantic/TF-IDF and hybrid percentiles cannot be used as misery ratings.
GFAR uses normalized Borda relevance (default depth 20) and greedy coverage gains.
Its score is selection gain, not mean satisfaction. Compare algorithms using
`evaluation.evaluate_satisfaction` only with suitable feature-rating proxies;
do not interpret its output on hybrid scores as satisfaction. Empty
lists have undefined satisfaction. The notebook demonstrates this comparison.

The pipeline normalizes the full catalogue, then filters explicit eligible/excluded
IDs before candidate selection and aggregation. Database runs
also filter captured member exclusions by database UUID or exact category/category_name.
The recommendation-only CLI/database adapter does not enforce budget, dates,
operating hours, accessibility or routing feasibility. Its undefined utility/
feasible-date fields remain SQL NULL and it does not certify an itinerary.
The production web API invokes [Module H and E3](docs/optimizer_app_integration.md)
separately, using explicit conditions and verified planning-data inputs.

## Collection and PostgreSQL

See [data workflows](docs/data_workflows.md) for API collection, JSON replay,
cleaning, deduplication, feature mapping and generated output. Generated data lives
under ignored root `data/`; collection cannot overwrite package source or activate
the database. Live collection is not a reproducible historical snapshot.

Copy `.env.example` to `.env` locally and configure PostgreSQL, or export
`DATABASE_URL`. Database commands load `.env` from the current directory. Never
commit credentials. Verify initialization on an empty disposable database first:

```powershell
uv run --locked --extra postgres ourney-travelsync db-init --directory database
uv run --locked --extra postgres ourney-travelsync db-import src/ourney_travelsync/data/travelsync_poi_metadata_enriched_v3.csv --validate-only
uv run --locked --extra postgres ourney-travelsync db-import src/ourney_travelsync/data/travelsync_poi_metadata_enriched_v3.csv
uv run --locked --extra postgres ourney-travelsync db-check
uv run --locked --extra postgres ourney-travelsync db-activate NEW_DATASET_UUID
uv run --locked --extra postgres ourney-travelsync db-recommend GROUP_UUID CONSTRAINT_UUID --algorithm gfar
```

For these standalone database commands, groups, preferences, and constraints must
already exist through repository functions. The web API uses a separate schema. `db-recommend` creates a
run, reads its captured inputs, and saves separate individual/group result fields
in one transaction. Later preference/head changes do not alter its inputs. See
[DB contracts](database/CONTRACTS.md) and [CSV mapping](database/CSV_MAPPING.md).

For later head changes use `db-activate NEW --expected-head CURRENT`. Import alone
does not activate. Existing schemas require explicit `db-migrate --directory
database`; initialization refuses nonempty schemas. Migration 002 uses
1–5 preference scores and permits undefined result fields to remain null.
It refuses databases with historical recommendation results, which need manual
review instead of automatic rescaling. Installed wheels require an explicit checkout/source-distribution
`database/` directory for schema operations.

## Verification and limits

```powershell
uv run --locked pytest -q
uv run --locked --extra ingestion --extra postgres --extra viewer pytest -q
uv run --locked python scripts/tie_diagnostics.py
uv build
```

Default tests are offline and need neither API keys nor PostgreSQL. To opt into DB
checks, explicitly export `TRAVELSYNC_TEST_DATABASE_URL` for a disposable database,
then run `uv run --extra postgres pytest -q integration_tests`. This creates and
drops a uniquely named test schema. Never point it at a shared database.
CI runs minimal and optional-dependency suites, installed-wheel checks, and
disposable PostgreSQL tests. See [package architecture](docs/architecture.md)
and [test commands](docs/optimizer_verification.md).

Rule labels, tied category scores and narrow example profiles limit evaluation.
Source-composition diagnostics do not measure recommendation quality or fairness.
Data-provider terms still apply. No project license is specified.
