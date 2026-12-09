# API contract: Phase 3 (chat assistant + memory)

> **Implemented (Phase 3)**: `backend/app/api/chat.py`, `backend/app/services/chat.py`,
> `backend/app/services/memory.py`, chat graph `backend/app/ai/agents/chat.py`, tools
> `backend/app/ai/tools/chat_tools.py`, migration `a7c3e9f1b2d4` (tables `chat_conversations`,
> `chat_messages`, `user_memory`; agent run kind `chat`). Background: [ai.md](ai.md) section 13.

The user chats with EcoHealth. Every message goes through the **same Supervisor, specialist
agents and tools as Phase 2** ([api-contract-phase2.md](api-contract-phase2.md)), so answers
use real data and approved sources, and every message creates a visible **agent run**
(`kind: "chat"`) that the client follows with `GET /agent/runs/{run_id}/stream`.

## Common rules

- **Auth:** every endpoint needs `Authorization: Bearer <access token>`. Another user's
  conversation, memory item or member returns **404**.
- **Times** are ISO 8601 in UTC (calendar suggestions: local time with offset).
- **Names never go to an LLM.** The question, the last 4 messages and the approved memory are
  pseudonymised (member names -> labels such as "Father") before any agent sees them; answers
  are mapped back to the owner's member names in code.
- **AI problems are never errors.** If any AI step fails, the reply is a safe summary from the
  risk engine (run `status: "fallback"`). An internal error saves the reply
  "Sorry, something went wrong…" (run `status: "failed"`).

## How one message is answered

1. **Emergency words** (chest pain, can't breathe, fainting, unconscious, having a stroke, …):
   no agents run; the reply is a fixed message to **call 112** / go to the nearest emergency
   department.
2. **Supervisor** (gpt-oss-20b) reads the question + last 4 messages + approved memory, may call
   **`web_search`** once (only when a Tavily key is set AND the question has news intent: GRAP,
   warnings, road closures, ...), then decides the **intent**
   (`current_risk`, `best_time`, `why_risk_high`, `trip_question`, `health_guidance`,
   `out_of_scope`) and picks **the minimum agents needed (at most 3)** (e.g. "Can Papa walk now?" ->
   Environment, Activity Planner, Research). `out_of_scope` gets a short polite redirect, no
   other agents.
3. **Specialists** (gpt-oss-20b) call the deterministic tools (risk engine, safe hours, trip
   plan, knowledge search). In chat the Activity Planner and the Travel agent may also call
   **`create_calendar_event`** (a suggestion only); the Travel agent may call `web_search`
   (news intent only). At most **5 tool calls per run**; `find_safe_hours` only for the member
   the question is about.
4. **Assistant writer** (gpt-oss-20b) answers in **2-6 short sentences** from tool results and
   approved passages only, with source ids and the ids of the web results it used (only those
   become `web_sources`). Invalid JSON or a rate limit: one retry after the Retry-After wait,
   then one shorter try, then the safe template reply.
5. **Safety & Verification** (deterministic filter + gpt-oss-20b) checks it; **max 1 revision**,
   then the safe template reply.

Every tool call is a `tool_call` / `tool_result` trace event. The run's `plan` has an extra
`intent` field; the writer's agent id is `assistant` ("Assistant writer").

## Chat

### `POST /chat/conversations`  `{title?}` -> 201 `{id, title, created_at}`

`title` max 100 characters. Without a title, the first question becomes the title (60 chars).

### `GET /chat/conversations` -> `[{id, title, updated_at}]`

The latest 20, most recently updated first.

### `GET /chat/conversations/{id}` -> `{id, title, messages: [Message]}`

| Field | Type | Notes |
|---|---|---|
| `id` | uuid | |
| `role` | `"user"` \| `"assistant"` | |
| `content` | string | Assistant replies use the owner's member names. If web results were used, the content ends with a **"From the web:"** list (title, date, link). |
| `run_id` | uuid \| null | The agent run that answered (also set on the user's question) |
| `sources` | `[{title, publisher, url}]` | Approved health sources (`url` may be null) |
| `memory_suggestions` | `[{member_id, member_name, text}]` | Suggested by the assistant, **never saved by it**: the client shows them and saves one with `POST /memory` only when the user confirms. `member_id` null = the whole family. |
| `web_sources` | `[{title, url, published_date}]` | "From the web" (news only, never used for medical advice) |
| `calendar_suggestions` | `[{title, start, end, note}]` | Suggested events (local ISO times with offset); download one with `POST /calendar/ics` |
| `created_at` | datetime | |

Messages are oldest first.

### `DELETE /chat/conversations/{id}` -> 204

Deletes the conversation and its messages (the agent runs stay in the Activity Center).

### `POST /chat/conversations/{id}/messages`  `{content}` -> 202 `{message_id, run_id}`

`content`: 1-1000 characters. The question is saved at once; the assistant reply is saved when
the run finishes. Follow progress with `GET /agent/runs/{run_id}/stream`; on `done`, reload
the conversation.

| Status | When |
|---|---|
| 202 | Run started |
| 404 | Conversation not found, or no family members yet |
| 409 | No home location set (as the risk APIs) |
| 422 | `content` empty or longer than 1000 characters |
| 429 | Over the daily limit (`CHAT_DAILY_MESSAGE_LIMIT`, default 20 per user per UTC day); header `Retry-After` (seconds) |

### `GET /chat/usage` -> `{used, limit, resets_at}`

`used` = chat messages (chat runs) today (UTC); deleting a conversation does not give them
back. `resets_at` = next UTC midnight.

## Memory (user-approved only)

Short preferences, routines and habits ("Papa walks at 6 AM", "prefers indoor exercise").
Health conditions stay in the member profile. Max **50** items per user. The LLM sees approved
memory only (pseudonymised).

### `GET /memory` -> `[{id, member_id, member_name, text, source, created_at}]`

Newest first. `source`: `"chat"` (confirmed from a suggestion) or `"user"` (typed).

### `POST /memory`  `{member_id?, text, source?}` -> 201 item

`text` 3-200 characters. `source` is optional (`"user"` default; send `"chat"` when the user
confirms a `memory_suggestion`). 404 if `member_id` is not one of the user's members, 409 over
50 items, 422 if the text names a health condition (or breaks the safety rules).

### `DELETE /memory/{id}` -> 204

## Calendar

### `POST /calendar/ics`  `{title, start, end, note?}` -> 200 `text/calendar`

Returns a downloadable `.ics` file (one VEVENT, times in UTC). `start`/`end` must include a
time zone offset; `end` after `start`, at most 7 days. No calendar service is contacted and
nothing is stored.

## Tools added in Phase 3

| Tool | Who | What |
|---|---|---|
| `web_search` | Supervisor (chat), Travel agent (chat) | Tavily via `langchain-tavily`; only when `TAVILY_API_KEY` is set. Current events only (GRAP orders, IMD heat/cold wave warnings, road closures, snowfall, landslides). Trusted domains: caqm.nic.in, mausam.imd.gov.in, ndma.gov.in, pib.gov.in, newsonair.gov.in, thehindu.com, indianexpress.com, hindustantimes.com (checked again in code). Basic search, max 3 results, cached 1 hour per query, max 10 searches per user per day (`WEB_SEARCH_DAILY_LIMIT`). The query is scrubbed and refused if it contains personal details. Returns `{title, url, snippet, published_date}`. |
| `create_calendar_event` | Activity Planner, Travel agent (chat) | Suggests `{title, start, end, note}` (max 3 per answer, within 60 days, max 24 h). Never creates anything. |

## Demo question

"Is GRAP in force in Delhi today and should Father skip his walk?" (in `scripts/chat_demo.py`).
With a Tavily key the Supervisor searches the trusted sites and the answer lists the links
under "From the web"; without one the answer says it has no information about GRAP today.

## Differences from the original Phase 3 brief

- `chat_messages` also has `web_sources` and `calendar_suggestions` (JSONB) so the reply can be
  shown again exactly; `GET /chat/conversations/{id}` returns them.
- `POST /memory` accepts an optional `source` (to record confirmed chat suggestions).
- The chat limit has its own counter (chat runs per UTC day); chat does not use the advice
  run limit (`AI_USER_DAILY_RUN_LIMIT`).
- `web_search` is offered to the Travel agent only in chat runs (Phase 2 trip advice has no
  place to show "From the web" links).
