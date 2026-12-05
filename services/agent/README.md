# TravelSync agent service (port 8005)

The AI behind `@TravelSync` in the trip chat. Same contract as the mock (`contracts/agent.*.json`),
so the backend only needs `AGENT_URL=http://localhost:8005`.

| Piece | File | What it does |
|---|---|---|
| HTTP | `main.py` | `POST /agent/turn`, `GET /health` (selected provider, active brain and model) |
| Brain | `brain.py` | Shared tool loop with up to 16 model steps and 24 tool calls per attempt, including settings confirmation and rules fallback |
| Providers | `providers.py` | Gemini SDK adapter and Groq/OpenAI Chat Completions adapters |
| Tools | `tools.py` | read-only: `get_plan`, `find_places`, `check_hours`; `validate` checks every suggestion |

Safety: tools read data or prepare confirmation requests; they do not write to the database.
A suggestion is dropped unless the stop exists, is not locked, the place is real and
not in the plan, and it is not closed at that time. Member identity fields are replaced by "Member 1, 2…".
User-written chat text and place facts go to the provider handling the turn.

The model receives up to 32 recent in-scope messages, with up to 1,200 characters per
historical message, plus the current request and saved planning settings. The configured
completion limit is 16,384 tokens per model response. Replies can compare multiple options
using the itinerary and tool evidence.

## Combined itinerary edits

Name up to eight additions, removals, or replacements in one chat request. Use separate
clauses and name both places for a replacement. For example, `@ai Remove Aquarium and
add City Museum on 2026-11-06 at 13:30`. A new visit on a multi-day trip needs an explicit
date. Its start time is optional. A named replacement uses the original visit's start.

The API uses the saved candidate pool and prepares one draft for the group vote. It
checks every edit together, preserves protected visits and other scheduled start times,
and verifies the complete itinerary again at approval. A conflicting edit prevents the
batch from being applied. Visit-duration and lock changes use their own confirmation flow.

## Visit duration and place locks

The agent also exposes `set_visit_duration(item_id, duration_min)` and
`set_place_lock(item_id, locked)`. Both use an existing scheduled `item_id` and
return a confirmation request; the agent service does not write to the database.
Only the trip owner can confirm these settings changes.

- A duration change keeps all existing places, validates the adjusted schedule,
  and creates a draft for the normal group vote. Other stops may move within the
  same day to fit; protected start times and unaffected dates remain fixed.
  An infeasible change leaves the current plan intact.
- A lock or unlock reuses the Plan screen's protection controls. Confirmation
  changes only lock metadata, preserving the schedule and existing plan votes.
- Confirmed reservations and visits that have started cannot be edited through
  either tool. Stale or already handled confirmations cannot execute again.

Examples: `@ai Set the visit duration for Busan Museum to 90 minutes`,
`@ai Lock Busan Museum`, `@ai 부산박물관 방문 시간을 90분으로 바꿔줘`, and
`@ai 부산박물관 잠금 해제해줘`. Ambiguous names require clarification.

## Select a provider

`AGENT_PROVIDER` accepts `openai` (default), `groq`, `gemini`, or `rules`.
The default order is GPT-6 Luna (`OPENAI_API_KEY`, `OPENAI_MODEL=gpt-6-luna`),
Groq Qwen (`GROQ_API_KEY`, `GROQ_MODEL=qwen/qwen3.8-27b`), then Gemini
(`GEMINI_API_KEY`). Providers without keys are skipped. Local rules answer if no
configured model succeeds. Explicit `groq` mode uses Qwen then Gemini; `gemini`
uses Gemini only; `rules` bypasses all models.
All providers share one 180-second model budget. With all three configured,
Luna initially receives 90 seconds, Qwen receives 60 if Luna uses its share,
and Gemini receives the remaining 30. Unused time carries forward. Luna does
not retry; Qwen allows up to five retries per turn for retryable errors,
reusing tool history and applying backoff within its remaining budget.
Each model request can wait up to 60 seconds, bounded by the remaining model budget.
The API waits up to 210 seconds for the agent (`AGENT_TIMEOUT_SECONDS`), leaving headroom
for tool execution and final validation. Restart/rebuild both the agent and API after updating.
Keys belong only in the ignored root `.env`, exported environment, or deployment secret configuration.

For Docker, set these entries in the root `.env`, then rebuild the agent:

```dotenv
AGENT_PROVIDER=openai
OPENAI_MODEL=gpt-6-luna
GROQ_MODEL=qwen/qwen3.8-27b
```

Supply `OPENAI_API_KEY` for Luna, `GROQ_API_KEY` for Qwen backup, and
`GEMINI_API_KEY` for the last model fallback.

```powershell
docker compose up -d --build agent
```

`GET /health` reports the configured primary and the brain available based on API keys.
An invalid provider reports `ok: false`. Model failures produce sanitized `provider_error` tool summaries if the turn goes to rules. Explicit Gemini mode retains its
legacy `gemini_error` name. Model responses never execute arbitrary functions: the shared loop
dispatches only the allowlisted read tools and validates suggestions through `TripData.validate`.
Groq and OpenAI validate argument schemas and require one complete swap at the original start time.

## Paired Korean/English trials

Run from the repository root, using an environment installed from `services/agent/requirements.txt`:

```powershell
python services/agent/trial_models.py --output output/agent-trials/dry-run.json
# With GROQ_API_KEY exported in this shell:
python services/agent/trial_models.py --live --output output/agent-trials/live-01.json
```

The default dry run lists 32 planned turns, all marked `not_run`: eight synthetic scenarios in both
languages, with both candidates selected. In live mode, greetings and context-free
ambiguous requests are handled locally without a model request. Admitted turns
call Groq directly; the runner never writes production chat,
reads the app database, calls the availability service, or substitutes rules/Gemini responses. It uses
the production tool and validation methods over in-memory synthetic places and fixed hours.
The cases cover greetings, rain, walking, locked stops, unknown/closed hours, ambiguity, and no plan.

Each model receives the same system prompt, tool schemas, case context, temperature 0.2, low reasoning
effort, 8,192 completion-token cap, six-step bound, and 180-second loop budget. HTTP calls use at most
60-second timeouts; blocking I/O and final validation can extend elapsed time beyond the loop budget.
The first model alternates across cases/languages/repeats. `--repeats 3` repeats the paired set;
`--models MODEL_A MODEL_B` overrides the two candidate IDs if availability changes.

Reports record source/fixture/prompt/schema hashes, settings, individual replies/proposals, model
request counts, returned token usage, elapsed time, rejected proposals, and sanitized API failures.
Existing report files are never overwritten. Outputs under `output/` are ignored by Git.
There is no cross-model retry: failed requests remain failures. The runner pauses 10 seconds between
turns (`--pause-seconds 0..60`); multi-step turns can still hit token limits. A live run exits nonzero
if any model turn fails, after saving the report.

The automatic checks cover proposal presence, clarification on the ambiguous case, rejection by the
existing validator, and a Hangul-based language heuristic. Review Korean/English quality, unsupported
claims, and unknown-hours wording manually before choosing a model. These synthetic checks are not
relevance/satisfaction labels or proof of real-world itinerary feasibility; no winner is assumed.

Provider references: [Groq tool calling](https://console.groq.com/docs/tool-use/local-tool-calling),
[reasoning parameters](https://console.groq.com/docs/reasoning),
[rate limits](https://console.groq.com/docs/rate-limits).

## GPT-6 Luna testing

In the Git-ignored root `.env`, set `AGENT_PROVIDER=openai`,
`OPENAI_MODEL=gpt-6-luna`, and your `OPENAI_API_KEY`. Then, from the repository
root in PowerShell, run:

```powershell
docker compose up -d --build agent
Invoke-RestMethod http://localhost:8005/health
```

Keep the key in `.env`; never put it in a tracked file or command-line argument.
Existing shell environment variables take precedence over `.env` in Compose;
make sure they match the provider you selected.
The health response should show `brain: openai`, `provider: openai`, and
`model: gpt-6-luna`. Health reports configuration; it does not verify key validity,
model access, credits, or connectivity. If the app is not running yet, use
`docker compose up -d --build` after the project's normal dataset setup.

This adapter uses the existing `httpx` dependency, read tools, proposal validation,
and confirmation flow. [OpenAI's Luna documentation](https://developers.openai.com/api/docs/models/gpt-6-luna)
requires `reasoning_effort=none` for Chat Completions function calling. The adapter
sets that value, requires a tool call, disables parallel calls, caps each request
at 60 seconds and each turn at 180 seconds, and allows up to 8,192 output tokens
per request. It does not retry. In the app, a failed Luna turn falls through to
Qwen and then Gemini when their keys are configured. If all models fail, the
response includes a sanitized `provider_error` and the labelled rules fallback.

For a small synthetic smoke test, using a Python environment with
`services/agent/requirements.txt` installed, export `OPENAI_API_KEY` in the current
shell (the runner does not load `.env`). PowerShell can prompt without echoing
the key or placing it in command history:

```powershell
$env:OPENAI_API_KEY = [System.Net.NetworkCredential]::new('', (Read-Host 'OpenAI API key' -AsSecureString)).Password
python services/agent/trial_models.py --openai --live --case rain --language en --output output/luna-smoke.json
```

Omit `--live` for an offline dry run. Omit `--case` and `--language` for all eight
cases in English and Korean (16 turns, with up to six model requests per admitted turn).
Greetings and context-free ambiguous requests are answered locally with zero
model calls and recorded as `status: local`; they are not counted as provider answers.
The runner disables all fallback, preserves failures and token usage, returns a
nonzero exit code on provider failure, and refuses to overwrite existing reports.
Use a new output filename for each run. Its live mode reads exported environment
variables, not `.env` automatically; export the key again in a new shell when needed.
These fixtures assess tool behavior, not real itinerary feasibility or model quality.

To select Qwen as primary explicitly, set `AGENT_PROVIDER=groq` in `.env` and in the current shell
(`$env:AGENT_PROVIDER = 'groq'`), then recreate the agent with the Compose command
above. Without an explicit selection, Luna is primary.

## Run locally

```bash
cd services/agent
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export OPENAI_API_KEY=...   # Optional GROQ_API_KEY and GEMINI_API_KEY enable backups
DATABASE_URL=sqlite:///../../api/travelsync.db AVAILABILITY_URL=http://localhost:8001 uvicorn main:app --port 8005
```

Then start the API with `AGENT_URL=http://localhost:8005`. Optional: `GEMINI_MODEL` (default `gemini-3.8-flash`).

## Test (no key or internet needed — fake Gemini and Groq transports)

```bash
python -m pytest -q
```


## Product scope and provider errors

Lodging (including caravan/camping/glamping sites) is excluded from `find_places`
and replacement proposals, including catalogue top-ups and legacy recommendation
lists. Detailed lodging metadata and source classification rules are checked.
Visit-duration changes and tourist opening-hours checks do not apply to lodging;
existing saved schedules are retained rather than automatically edited.

`request_scope.py` checks each request locally before database access or provider
selection, and again before the shared model loop. Unrelated writing, code,
translation, homework, and other unrecognized requests receive a local English or
Korean capability/clarification reply. Greetings and help also use no model tokens.
The `scope_guard` trace identifies these responses; they never create a proposal
or pending action. No paid classifier is used, and provider fallback cannot bypass
the check. Unrelated recent chat is omitted from admitted model context.

Recognized trip planning, recommendations, opening hours, visit settings, group
voting, and application explanations can reach the existing tools/model loop.
Short follow-ups inherit scope only from the latest relevant user message; unknown
wording asks for clarification locally. This deterministic English/Korean gate is
a routing heuristic: it can reject unfamiliar valid phrasing and does not prove
semantic relevance or prevent every adversarial mixed request. The system prompt
also limits responses to application functionality and available tools.

Planning confirmations now persist in the API's chat JSON, scoped to the user,
question and itinerary version. Short affirmative/negative replies are handled
without another model call. Every confirmation question emitted by the model must
include `pending_action`; the backend creates and validates the trusted envelope.
See [conversation and re-planning](../../docs/conversation_state_and_replanning.md).
Gemini now applies the remaining turn budget to each SDK request, retaining the
20-second cap and one attempt. A candidate with missing final prose is handed to
backend validation using a deterministic sentence; it is not certified by the LLM.

Named replacement requests use the API's shared deterministic intent parser and
[pre-vote repair gate](../../docs/localized_itinerary_repair.md). Model/rule output is
only a suggestion until that backend gate stores an E3-validated draft. Approval
applies the exact stored schedule without another optimizer call. Unknown or provisional
replacement hours cannot qualify for voting. Ambiguous targets require clarification.
Build the agent image from repository-root context (Compose is already configured).

Chat supports indoor alternatives and less walking. Budget optimization, cheaper-plan
suggestions and cost filtering are excluded. Agent tools omit price fields. Opening
hours checks keep the itinerary's pinned dataset; unknown hours remain unknown.

Provider failures retain sanitized reason codes for model unavailability,
quota/rate limits, overload and timeouts. Raw provider payloads and keys are not
logged. Existing chat messages retain their saved summaries.

Rebuild the agent after source or provider configuration changes:

```powershell
docker compose up -d --build agent
```

Compose's development web server picks up source edits. A separately built frontend
needs a new build. Existing chat history and database records are not rewritten.
