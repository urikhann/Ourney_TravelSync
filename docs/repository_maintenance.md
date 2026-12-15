# Repository maintenance

## Maintained source and local working files

The application code lives in `api/`, `web/`, `services/` and
`src/ourney_travelsync/`. Database definitions, service contracts and tests remain
part of the maintained repository. Runtime behavior is described in the
[application guide](application_guide.md), [planning rules](planning_rules.md) and
[service documentation](README.md).

The CSVs and compressed manifests under `src/ourney_travelsync/data/` are release
inputs or compatibility fixtures. Regression tests use V1 and V2. The standalone
loader defaults to V3, Compose defaults to V4, and V5 can be selected explicitly. See
[dataset snapshots](dataset_snapshots.md).

Root `data/`, `output/`, `.tmp/`, `.uv-cache/`, virtual environments and
`node_modules/` contain local inputs, reports, caches or installed dependencies.
Keep local database backups, collected evidence, downloaded models and secrets
outside submission archives. After the intended changes are committed, use Git's
tracked tree as the archive source. The tracked
[comparison notebook](../notebooks/compare_recommenders.ipynb) accompanies the
source.

## Command entry points

Prefer the `ourney-travelsync` CLI for package operations. These small scripts
remain compatibility entry points rather than duplicate implementations:

| Script | CLI command |
|---|---|
| [init_db.py](../scripts/init_db.py) | `db-init` |
| [check_db.py](../scripts/check_db.py) | `db-check` |
| [import_poi_csv.py](../scripts/import_poi_csv.py) | `db-import` |
| [activate_dataset.py](../scripts/activate_dataset.py) | `db-activate` |
| [run_pipeline_to_db.py](../scripts/run_pipeline_to_db.py) | `collect-to-db` |

These commands operate on the package database. The application database uses
the separate [deployment snapshot workflow](deployment_snapshot.md).

## Collection, diagnostics and reproducibility tools

| Purpose | Retained tools |
|---|---|
| Collect and review POI evidence | [daily collection](../scripts/collect_poi_enrichment_daily.py), [targeted enrichment](../scripts/targeted_enrichment.py) |
| Prepare and import hours | [normalize hours](../scripts/normalize_poi_hours.py), [import normalized hours](../scripts/import_normalized_hours.py) |
| Reproduce the V4 promotion | [promotion tool](../scripts/promote_poi_enrichment.py), [historical readback](../scripts/verify_enrichment_import.py) |
| Reproduce the V5 hours amendment | [provisional schedule importer](../scripts/import_v5_provisional_schedules.py) |
| Check recommendation integration | [tie diagnostics](../scripts/tie_diagnostics.py), [metadata validation](../scripts/verify_metadata_import.py), [E5 comparison](../scripts/verify_e5_integration.py) |
| Check releases | [deployment artifacts](../scripts/verify_deployment_artifacts.py), [installed wheel](../scripts/verify_installed.py) |
| Compare repair engines offline | [localized repair benchmark](../scripts/benchmark_localized_repair.py) |

Use the packaged snapshots for fresh installations. The historical promotion
and readback tools require their original evidence or database state. The E5
comparison script reads historical code from Git and requires the local cache at
`experiments/individual_scoring_20261105/cache/`. The V5 amendment script is a guarded one-time operation. Save
generated reports under ignored `output/`.

## Release checks

Use [the test guide](optimizer_verification.md) for the component environments and
CI coverage. `uv build` produces a source distribution and wheel; package source
selection is defined in `pyproject.toml`. The maintained notebook is included
explicitly, so local research folders cannot enter a release by accident.

Validate the packaged deployment with
`python scripts/verify_deployment_artifacts.py`. Existing dataset manifests,
request snapshots, source labels and compatibility fixtures retain their original
contents during documentation or repository-organization changes.
