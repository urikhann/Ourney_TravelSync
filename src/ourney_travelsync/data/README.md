# Official POI snapshot

The standalone Python loader and CLI default to `travelsync_poi_metadata_enriched_v3.csv`, containing 3,570 POIs, 72 columns, SHA256
`3e35a4722b71d788d63c9ac1e4b5060c1df931a54cec739d7475389f404ec5e9`. It preserves every row and all 29 core
columns of the v2 snapshot below, adding 43 metadata and provenance columns.
The loader retains all columns and the same ten binary feature labels. E5 hybrid
also uses retained metadata for semantic relevance; see [E5 scoring](../../../docs/e5_hybrid.md).
The application uses its separately selected deployment snapshot: Compose defaults
to V4, while V5 requires explicit selection and activation. See
[dataset snapshots](../../../docs/dataset_snapshots.md).
Database imports retain the additions in `enriched_metadata`. Operating text and
verification fields remain source metadata; they do not establish availability.

V3 provides 2,252 non-missing `description_summary` values (63.1%); the literal
`NULL` is missing. Description text, source references, and provenance are retained as supplied.
The source fields do not establish current venue hours or independently verified
recommendation relevance.

The previous `travelsync_poi_metadata_enriched_v1.csv` remains available for
snapshot comparison (SHA256
`583046906e737845fe5673487a40f79a84401c146f23df516c8c39af94e33eb4`).
Existing databases require an explicit import as a new version; startup does not replace existing dataset snapshots.

## Korean and English POI glossary

[`poi_glossary.json`](poi_glossary.json) covers the category paths, detailed categories,
and cuisine labels in the V3, V4, and V5 catalogs. It also covers available representative
activities and menu values that occur for at least two POIs in any of those catalogs.

For a category path, resolve any numeric code through `category_codes`, then split the
Korean path on `>` and look up each trimmed segment in `category_terms`. Detailed categories,
cuisines, menu items, and activities use the full trimmed source value as the lookup key.
The keys retain the original wording. Use `category_ko_overrides` for corrected Korean
display text where an override is present.

`official_place_names` stores sourced English names by exact catalog POI ID alongside
the original Korean name. English displays can show the listed name with Korean text
available for navigation. Use the Korean catalog name when a POI has no sourced English
entry or manually romanized label. Some brand terms in category paths use editorial transliterations.

### Visitor-facing copy

[`poi_visitor_copy.json`](poi_visitor_copy.json) contains reviewed display edits and
translations keyed by source wording. It supplements the glossary for descriptions,
menu items, activity details, operating notes, and manually romanized place names.
The place-detail API returns
these alongside the original metadata and source references. The detail sheet
labels source-language text where a translation is missing. Operating notes retain
their source dates and are separate from availability and itinerary rules.

The packaged `poi_translations.json.gz` stores display translations by POI ID,
field, and SHA-256 source revision. The revision includes the field text and its
catalogued provenance when available. Matching revisions can be reused across
snapshot versions. The app selects a version before looking up display copy.
When a POI-specific revision is unavailable, display uses the source copy or an
applicable glossary term. To rebuild the index after reviewing edits, run
`python api/scripts/build_poi_translations.py` in the API environment.

The input `poi_english_source_copy.json.gz` contains 191 accepted Busan and KTO
source records linked to 189 catalog POIs. It records the provider, record ID,
retrieval date, source fields and English copy. The builder binds English names
and descriptions to catalog revisions. Provider addresses, menus, activities,
hours and closure notes appear in the detail sheet as source evidence. These
reports do not update the operating schedules used by the planner.

[`poi_romanized_addresses.json`](poi_romanized_addresses.json) contains romanized
labels for catalog addresses. The detail sheet also shows the Korean address for
local navigation. To refresh the file, run `python scripts/romanize_poi_addresses.py`
in an environment with `korean-romanizer==0.28.0`.

## Previous core snapshot


`travelsync_final_places_v2.csv` contains the core fields used by the enriched
catalogue. Its checksum supports byte-level snapshot verification.

- SHA256: `5fe6fc689b10c03b0a4b1dd6ff99db4cf33e0d2478b20aaf32a6c51929127a15`
- 3,570 records, 29 columns, 3,570 unique external `place_id` values.
- Sources: 345 TOUR_API, 106 TOUR_API+KAKAO, 3,119 KAKAO.
- Ten independent binary labels, at least one per POI, in this exact order:
  `food, cafe, nature, history, art, shopping, activity, entertainment, relax, festival`.
- v2 contains 21 distinct feature vectors. Labels are rule-based assumptions,
  not ground-truth user relevance judgments.

The installed loader uses `importlib.resources`; `load_places(path)` accepts an
explicit external CSV. Generic loaders do not require 3,570 rows. Fixed identity
checks live separately in `tests/test_snapshot.py`.

The CSV `place_id` is an external identity (`tour:…` / `kakao:…`). PostgreSQL uses
`poi_id = uuid5(NAMESPACE_URL, 'travelsync:' + place_id)` and the composite key
`(poi_id, dataset_version)`. Database recommendations preserve the database UUIDs.
`dataset_version` is a separately assigned immutable import snapshot, not the
filename's v2 suffix. The import's `input_sha256` hashes normalized validated rows;
it is distinct from the byte checksum above.

The collection pipeline is under `ingestion/`. A CSV alone does not reconstruct
the API responses or exact execution that generated it; replay requires raw inputs
and a run manifest.
Live collection can change; fixed-JSON reprocessing is a separate workflow.
Generated files go in ignored root `data/`, never here. Importing generated data
does not replace this file or activate a database dataset.

See [data workflows](../../../docs/data_workflows.md) and
[CSV mapping](../../../database/CSV_MAPPING.md) for processing and import.
