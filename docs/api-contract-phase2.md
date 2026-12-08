# API contract: Phase 2 (agentic core)

> **Implemented (Phase 2)**: `backend/app/api/agent.py`, `backend/app/services/agent_runs.py`,
> agents in `backend/app/ai/agents/`, tools in `backend/app/ai/tools/`, migration
> `e4b7c2d9a1f6` (tables `agent_runs`, `agent_run_events`, column `advice.run_id`).
> Background: [ai.md](ai.md) section 12.

Advice is now written by a **Supervisor** and **specialist agents** that choose their own
tools. Every run is recorded as short, human-readable **trace events** that the frontend can
show live (Activity Center). Levels, scores, best hours and all calculations still come only
from deterministic code (the risk engine, the Trip Health Plan), exposed to the agents as tools.

## Common rules

- **Auth:** every endpoint needs `Authorization: Bearer <access token>` (also the SSE stream).
  Another user's run, trip or advice returns **404**.
- **Times** are ISO 8601 in UTC.
- **Names:** agents and stored events only ever use member **labels** ("Father", "Member 2").
  When events, plans or advice are served to their owner, labels are replaced by the owner's
  real member names.
- **AI problems are never errors.** A run whose AI part fails ends with `status: "fallback"`
  and template advice.

## Run object

| Field | Type | Notes |
|---|---|---|
| `id` | uuid | Run id |
| `kind` | `"daily"` \| `"trip"` | |
| `trip_id` | uuid \| null | Trip runs only |
| `status` | `"running"` \| `"done"` \| `"fallback"` \| `"failed"` | `done`: AI advice approved by Safety & Verification; `fallback`: template advice (AI off, over its limit, failing, or rejected twice); `failed`: an internal error (no new advice stored) |
| `plan` | `{reasoning, steps: [{agent, why}]}` \| `{}` | The Supervisor's plan; `{}` when no plan was made |
| `agents_used` | string[] | e.g. `["supervisor", "environment", "activity_planner", "research", "writer", "verifier"]` |
| `tokens_total` | int | All LLM tokens of the run |
| `started_at`, `finished_at` | datetime, datetime \| null | |
| `events` | Event[] | Only in `GET /agent/runs/{id}` |

Agent ids: `supervisor`, `environment`, `activity_planner`, `research`, `travel`, `writer`
(the Advisor), `verifier` (Safety & Verification), `system` (code steps: risk engine, final).

### Event

```json
{"seq": 5, "ts": "2026-12-09T03:16:51Z", "agent": "environment", "type": "tool_result",
 "title": "Environment agent: AQI 90 (Satisfactory), 14 °C, UV 0", "detail": "tool: get_current_conditions",
 "duration_ms": 1}
```

| Field | Notes |
|---|---|
| `seq` | 1, 2, 3... per run |
| `type` | `plan`, `tool_call`, `tool_result`, `handoff`, `review`, `revise`, `final`, `error` |
| `title` | Short sentence, starts with the agent's display name |
| `detail` | Optional extra text (plan steps, review problems, a specialist's short report); never raw prompts |
| `duration_ms` | Optional |

Events older than **30 days** are deleted (`cleanup_agent_run_events()`, run whenever a new run starts).

## POST /agent/advice/today

Starts today's family advice in the background. Empty body.

- `202`: `{"run_id": "…", "cached": false}`. Follow it with the stream below. If a daily run is
  already running (started in the last 10 minutes), its `run_id` is returned instead of a new one.
- `200`: `{"run_id": "…" | null, "cached": true}`: today's advice is already stored; read it
  with `GET /advice/today`. `run_id` is `null` for advice stored before Phase 2.
- `409`: home location not set. `404`: no family members.

## POST /agent/trips/{id}/advice

Same as above for one trip (cached per trip per local day). `404`: trip not found or not yours.

## GET /agent/runs/{id}/stream

Server-Sent Events (`text/event-stream`). One `event` message per trace event (JSON as above),
in order, live while the run is going; then one `done` message, and the stream closes:

```
event: event
data: {"seq": 1, "ts": "…", "agent": "system", "type": "tool_result", "title": "EcoHealth: risk engine levels: Priya Low, Papa Moderate", "detail": "…", "duration_ms": null}

event: done
data: {"status": "done"}
```

Opening the stream for a finished run replays all events, then `done`. After 5 minutes the
stream sends `done` with the current status (`running`). The browser `EventSource` cannot send
an `Authorization` header: use `fetch()` with a streaming reader (or a polyfill that sets headers).

## GET /agent/runs/{id}

`200`: the run object with `events`. `404`: not found or not yours.

## GET /agent/runs?limit=20

`200`: the latest runs first (`limit` 1-50, default 20), without `events`.

## Changes to the advice endpoints

`GET /advice/today`, `POST /advice/today/refresh` and `GET /trips/{id}/advice` keep their
contract ([api-contract-advice.md](api-contract-advice.md)) and return cached advice as before.
Advice that is not cached yet is generated **synchronously by the new agent graph** (an agent
run is recorded). The advice object gains:

| Field | Type | Notes |
|---|---|---|
| `run_id` | uuid \| null | The run that produced it (`null` for older advice) |
| `members[].best_time` | `[{start, end, reason}]` | Daily advice: up to 2 best 2-hour daytime windows (UTC times; show in the user's time zone). `[]` for trips and older advice |
| `explanation` | object \| null | See below; `null` for older advice |

`explanation`:

| Field | Notes |
|---|---|
| `measurements` | `[{metric, value, unit, source, as_of}]`, e.g. `{"metric": "AQI (CPCB)", "value": 90.0, "unit": "AQI", "source": "open-meteo-air-quality", "as_of": "…"}`; trips: max AQI, min/max temperature and elevation per stop |
| `member_factors` | `[{member_id, profile: ["Asthma", "older adult"], factors: [{factor, value, unit, contribution_pct}]}]` (risk engine; trips: top factors with `value: null`) |
| `evidence` | `[{claim, kind: "measured" \| "forecast" \| "guidance", source_ids}]`: measured values and levels, best times, and each advice action with its health source ids |
| `sources` | `[{id, kind: "health" \| "data", title, publisher, url}]`: cited health sources plus `open-meteo` and `risk-engine` |
| `data_freshness` | `[{provider, source: "live" \| "cache" \| "stale", fetched_at, place}]` (`place` for trip stops) |
| `uncertainty` | Text: stale or missing data, indicative hourly AQI, seasonal estimates, sources awaiting medical review, the verifier's missing-data notes, why template advice was used |

## Differences from the Phase 2 brief

- **Supervisor check:** the Supervisor asks the LLM **only when code finds a gap** (no approved
  passage; conditions/forecast not checked; best hours missing for a member; trip plan not
  checked). With no gap it records "nothing important is missing" and hands off to the writer.
  At most one extra round in total.
- **A failing specialist** records an `error` event and the run **continues**; the gap it leaves
  goes to the Supervisor check. A failing Supervisor plan, writer or verifier means template
  advice (`fallback`). With no approved passage at all, the advice is the template.
- **Specialists stop early** when code sees their job is done (Environment: conditions and
  forecast fetched; Activity Planner: best hours for every member; Travel: plan and hospitals),
  so no extra closing LLM call is made. Their report is then the tool summaries.
- `agent_runs` has one extra column, `labels` (label to member id), used to show names to the owner.
- `POST` with cached advice answers `200` (not `202`); `run_id` may be `null` for pre-Phase 2 advice.
- Rate limits: on HTTP 429 the provider's `Retry-After` is honoured (max 20 s) before retrying.

## Token use

One measured daily run (3 members, live Delhi data, 2026-12-09): **16,347 tokens** in total
(gpt-oss-20b agents 13,932, gpt-oss-120b writer 2,415), 6 tool calls, no revision. Groq's free
tier allows 8,000 tokens per minute per model, so a run may wait for `Retry-After` and take
30-60 s. A revision adds about 2,500 tokens per round.
