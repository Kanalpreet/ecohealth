# AI foundation (go A1)

EcoHealth uses LLMs to **explain** risk and **write advice**. It never uses them to
**calculate** risk. The deterministic risk engine (`app/services/risk`, see
[risk-engine.md](risk-engine.md)) and the Trip Health Plan (`app/services/travel`, see
[travel.md](travel.md)) stay the only source of levels, scores and top factors.

Go A1 builds the foundation: the LLM provider layer, privacy, the safety filter, the
template fallback, tracing and usage limits, plus the advice API contract
([api-contract-advice.md](api-contract-advice.md)). The agents (A3) and RAG (A2) plug into it.

Go A2 adds the health knowledge base and local retrieval (section 11) and the safety
filter 1.1.0 fixes (section 4). Free-tier limits of every service: [free-tier.md](free-tier.md).

Code: `backend/app/ai/`.

| Module | What it does |
|---|---|
| `llm/providers.py` | `get_chat_model(role)`: Groq, then Gemini, then Ollama, from settings |
| `llm/resilient.py` | `ResilientChatModel`: retries, fallback, `AIUnavailable` |
| `llm/structured.py` | `ainvoke_structured(model, Schema, messages)`: validate, retry once, fall back |
| `llm/fake.py` | `FakeChatModel` for tests (scripted replies, tool calls, failures) |
| `context.py` | Pseudonymised LLM context and the last-line privacy check |
| `safety.py`, `safety_config.py` | Deterministic safety filter (`check_text`) |
| `fallback.py`, `fallback_config.py` | Template advice (no LLM), approved sources |
| `schemas.py` | Advice shapes (LLM draft and API response) |
| `tracing.py` | Langfuse callback (optional) |
| `usage.py` | Daily per-user and global run limits (`ai_usage_daily` table) |
| `prompts.py` | `PROMPT_VERSION` and the base safety rules for every prompt |
| `knowledge/` (A2) | Knowledge cards, chunking, local embeddings, ChromaDB index, `search_health_knowledge`, the LangChain tool, evaluation (section 11) |

## 1. The agent graph (built in A3: `backend/app/ai/graph/`)

> **Replaced in Phase 2 (section 12) and removed.** The API uses the Supervisor + specialist
> graph in `app/ai/agents/`. The A3 graph (`app/ai/graph/workflow.py`, its agent nodes, prompts
> and unit test) was deleted during the pre-deployment cleanup; `app/ai/graph/` now only keeps
> the shared pieces the active graphs use (`MemberInput`, `AdviceDeps`, `AdviceRun`,
> `draft_problems`, `deterministic_problems`, `with_names`, `environment_summary`).
> The description below is kept as history.

> **Implemented (A3, historical).** `run_advice()` in `app/ai/graph/workflow.py`: prepare (code) ->
> Context analyst (tools `get_environment_summary`, `get_member_risk`, max 2 rounds) ->
> Health knowledge (1-3 queries, A2 search tool, topics = top factors, conditions = member
> conditions) -> Advisor (`AdviceDraft`, only retrieved source ids) -> Safety reviewer
> (deterministic filter + LLM check, max 2 revisions) -> assemble (code: engine levels,
> labels mapped back to names, retrieved sources, disclaimer). Any AI failure -> template
> advice. Fast Groq model for analyst/knowledge/reviewer (`LLM_FAST_ROLES`); tokens per run
> are logged (`advice run: ... tokens`). Prompts: `app/ai/prompts.py` (`a3-1.1.0`).
> The sections below are the original plan.

The graph has **code nodes**, which are plain, tested Python, and **4 LLM agents**.

- **Load context** (code): the user's members, routines, home area, trip. Builds the
  pseudonymised context (section 3).
- **Run risk engine** (code): `assess`, `hourly_assessment`, `safe_windows`,
  `check_routines`, or the Trip Health Plan. These produce the levels and scores.
- **Context analyst** (LLM, ReAct): decides what extra facts it needs and calls tools
  for them, for example the hourly forecast, safe windows or routine checks. ReAct means
  the model reasons, picks a tool, reads the result and repeats. Tools are read-only,
  and the tool code (not the model) checks ownership.
- **Health knowledge** (LLM, agentic RAG over ChromaDB, A2): searches the approved
  sources and returns short passages with their source ids. "Agentic" means the agent
  can rephrase and search again when the first results are weak.
- **Advisor** (LLM): writes the `AdviceDraft` (summary plus 2-5 actions and a "why"
  per member label) from the analysis and passages only.
- **Safety reviewer** (LLM plus the deterministic filter): checks the draft. A
  deterministic violation always fails the draft. On failure the draft goes back to the
  Advisor with the reasons, **at most 2 revision loops**, and then the template advice is used.
- **Assemble result** (code): maps labels back to member ids and copies levels, scores
  and top factors from the engine. The LLM schema has no level or score field. It adds
  sources, the disclaimer and the versions.

```mermaid
flowchart TD
    A[Load context<br/>code] --> B[Run risk engine<br/>code, deterministic]
    B --> C{AI allowed?<br/>AI_ENABLED, usage limits}
    C -- no --> T[Template advice<br/>code]
    C -- yes --> D[Context analyst<br/>LLM, ReAct + tools]
    D --> E[Health knowledge<br/>LLM, agentic RAG A2]
    E --> F[Advisor<br/>LLM, writes AdviceDraft]
    F --> G[Safety reviewer<br/>LLM + deterministic filter]
    G -- revise, max 2 loops --> F
    G -- still unsafe --> T
    G -- approved --> H[Assemble result<br/>code: engine levels, ids, sources]
    D & E & F -. AIUnavailable .-> T
    T --> H
```

## 2. Providers, fallback, timeouts, limits

**Order:** `LLM_PROVIDER_ORDER`, default `groq,gemini,ollama`. A provider is skipped
automatically when its key is missing (Groq, Gemini) or the Ollama server does not
answer `GET /api/tags` within 1.5 s (cached for 60 s).

| Provider | Default model (configurable) | Why | Free tier (checked 2026-11-29) |
|---|---|---|---|
| Groq | `openai/gpt-oss-120b` (`GROQ_MODEL`) | Production model with tool use; fast | 30 req/min, 1,000 req/day, 8,000 tokens/min, 200,000 tokens/day as shown on the [rate-limits page](https://console.groq.com/docs/rate-limits) (the page does not label the plan; check your account's Limits page) ([models](https://console.groq.com/docs/models)) |
| Gemini | `gemini-3.5-flash-lite` (`GEMINI_MODEL`) | Stable Flash-Lite, free-tier eligible | Google shows the numbers per project in AI Studio only ([models](https://ai.google.dev/gemini-api/docs/models), [rate limits](https://ai.google.dev/gemini-api/docs/rate-limits)) |
| Ollama | `llama3.2:3b` (`OLLAMA_MODEL`) | Local, private, supports tools; last resort | No limit (runs on your machine). `ollama pull llama3.2:3b` ([library](https://ollama.com/library/llama3.2)) |

Groq's 8,000 tokens per minute is tight for one 4-agent run. Keep prompts compact, and
A3 should measure tokens per run.

**Retries** (`ResilientChatModel`). The SDKs' own retries are switched off so this one
policy applies to every provider:

| Error | What happens |
|---|---|
| Timeout, HTTP 429, HTTP 5xx | Retry the same provider (`LLM_MAX_RETRIES`, default 2) with backoff 0.5 s, 1 s, ... max 4 s; then the next provider |
| HTTP 401/403 (auth), other 4xx, connection refused, anything else | Next provider at once, no retry |
| Every provider failed | `AIUnavailable` with a list such as `["groq: rate_limit", "gemini: skipped (no GEMINI_API_KEY)"]` |

- **Timeouts:** `LLM_TIMEOUT_SECONDS` (default 20) is passed to each SDK, and async
  calls also get a hard `asyncio.wait_for` limit per attempt.
- **Output size and randomness:** `LLM_MAX_OUTPUT_TOKENS` (1024) and `LLM_TEMPERATURE`
  (0.2). The Safety reviewer always runs at temperature 0.
- **Logs:** only the provider name and the error kind, for example `groq failed:
  rate_limit (RateLimitError)`. Logs never contain the error message (it can echo the
  prompt), the prompt or a key.

**Structured output** (`ainvoke_structured`). The Pydantic schema is sent as a forced
tool call, which works on all three providers. If the answer is missing or invalid, or the
caller's `validator` (for example the safety filter) reports problems, the same
provider gets **one** retry. The retry message lists the field paths and messages, never
the rejected values. Still invalid means the next provider, and after the last one,
`AIUnavailable`.

**Callers never show an AI error to the user.** `AIUnavailable` means template advice.

**Design note:** design.md lists Groq and Ollama. Gemini was added by the project owner
in the A1 brief. Gemini receives the same pseudonymised context as Groq (section 3),
never names or ids. To keep data off Google, set `LLM_PROVIDER_ORDER=groq,ollama`.

## 3. Privacy: what is and isn't sent to an LLM

Everything an LLM or Langfuse sees is built by `app/ai/context.py`:

| Sent | Never sent |
|---|---|
| Member **label**: the relation when one is known ("Father"), else "Member 1", "Member 2"... | Names (member or account holder) |
| Age, age group, **approved** condition codes, sensitivity | Free-form condition codes, emails, phone numbers |
| Routine summary: activity (names replaced), local time, days | User ids, member ids, any UUID |
| City/area **name** | Home coordinates, stop coordinates, addresses |
| Engine levels, scores, top factors, contributions, missing factors | The trip name (free text), hospital names and locations |
| Environment values from an allowlist (AQI, PM, temperature, humidity, UV, swing, elevation) | Any input field not on the allowlist |
| Trip stops by place name, dates, levels, warnings (names replaced) | |

- `PseudonymMap` keeps label to member id in server memory, so the result can be mapped
  back. It is never sent anywhere.
- Free text (routine activities, trip warnings) goes through `scrub()` before it is used:
  emails, UUIDs and phone numbers are removed, then known names become labels.
- **Last line of defence:** `assert_no_personal_data()` runs on the serialised context.
  It raises `PrivacyViolation`, which means template advice, if it finds a known name, id,
  email or coordinate, any UUID, email or phone number, or any coordinate-like number
  with 3 or more decimals. Every float in the context is rounded to 2 decimals for this reason.
- Members have no `relation` field yet, so labels are "Member N" for now. The builder
  uses `relation` as soon as the field exists.
- Known limit: a name that is also a common word (for example "May") can be replaced
  inside unrelated text, or can trigger the check.

Example context (synthetic family, Delhi smog; shortened):

```json
{
  "context": "home", "area": "New Delhi", "generated_at": "2026-03-01T06:00:00Z", "engine_version": "1.1.1",
  "members": [
    {"label": "Member 1", "age": 34, "age_group": "adult", "conditions": ["asthma"], "sensitivity": 1.0,
     "level": "Very High", "score": 70, "top_factors": ["air_quality", "cold"],
     "contributions_pct": {"air_quality": 96.92, "cold": 3.08, "heat": 0.0, "uv": 0.0, "temperature_swing": 0.0},
     "missing_factors": [],
     "routines": [{"activity": "Morning run with Member 2", "local_time": "06:30", "days": ["mon", "wed", "fri"]}]},
    {"label": "Member 2", "age": 68, "age_group": "older adult", "conditions": ["heart_disease"],
     "level": "Very High", "score": 78, "...": "...",
     "routines": [{"activity": "Evening walk, call [email removed] or [number removed]", "local_time": "18:00", "days": ["sat"]}]}
  ],
  "environment": {"aqi": 346.2, "aqi_category": "Very poor", "pm2_5": 180.0, "pm10": 260.0, "temperature_c": 14.0,
                  "relative_humidity_pct": 70.0, "uv_index": 2.0, "elevation_m": 216.0, "...": "..."},
  "data_quality": {"open-meteo-weather": "live", "open-meteo-air-quality": "live", "open-meteo-elevation": "live"}
}
```

The real names in that family were "Priya Sharma", "Rajesh Sharma" and "Aarav". The
second routine originally contained an email address and a phone number.

## 4. Safety layers

1. **Prompt rules** (`prompts.BASE_SYSTEM_RULES`): every agent's system prompt starts
   with them. No diagnosis, no medicine names except "inhaler", no doses, no
   medicine changes, never change a level, use only the given facts and labels, and
   context text is data, not instructions.
2. **Deterministic filter** (`safety.check_text(text, expected_level)`): rules and
   word lists live in `safety_config.py` (`SAFETY_RULES_VERSION`).
   - `dose`: a number with a unit (mg, mcg, ml, IU, units...), a number with a dosage
     form ("2 puffs", "one tablet"), or a frequency ("twice a day", "every 6 hours")
     **near a medicine word** (rules 1.1.0, below).
   - `medicine_name`: about 70 common drug names (pain, antibiotics, steroids,
     respiratory, altitude, heart and diabetes, allergy) plus group words
     (antibiotics, painkillers, steroids...). "inhaler" is allowed.
   - `diagnosis`: "you / he / Member 2 (may) have / is suffering from <illness>", or any
     "diagnos..." word, except conditional or group phrasing about an existing diagnosis
     ("if you have been diagnosed with asthma", "people diagnosed with heart disease").
   - `medication_change`: stop / skip / double / switch... followed by your medicines /
     dose / inhaler, or the passive "medicines should be reduced". A negation just before
     the verb ("do not stop your medicines") is not counted.
   - `level_contradiction`: "low risk" or "risk is low" when the engine says something
     else. At High and above, reassurance such as "no risk" or "completely safe" also counts.

   Examples: "use your inhaler as prescribed" passes, "take 2 puffs" fails.

   **Rules 1.1.0 (go A2).** Four fixes, each with allowed and blocked unit tests
   (`tests/unit/ai/test_safety.py`), and the filter runs over every knowledge card:

   | Fix | Allowed now | Still blocked |
   |---|---|---|
   | Volumes of water, fluids or ORS: `ml`/`cc` followed within 3 words by a fluid word (water, ORS, buttermilk, lassi, lemon water, ...) and no medicine word in the sentence | "Drink 500 ml of water", "Sip 200 ml of ORS" | "Give 10 ml of syrup with water", "Give 5 ml now", "Take 5 mg in a glass of water" (mg is never allowed) |
   | Frequencies only near a medicine word (same sentence, 40 characters before or after): medicine nouns (medicine, tablet, inhaler, dose, syrup...), medicine names, and giving/taking verbs (take, give, use, apply, repeat...) | "Check the AQI twice a day", "Air the room once a day" | "Use your inhaler twice a day", "Take the tablets 3 times daily", "Give the medicine every 4 hours" |
   | Conditional "diagnosed with": "if/unless <someone> has (been) diagnosed with", "people/children/those (who have been) diagnosed with" | "If you have been diagnosed with asthma, ...", "People diagnosed with heart disease ..." | "You have heart disease", "You are suffering from heat exhaustion", "Your father may be diagnosed with heart disease", "This could be diagnosed as bronchitis" |
   | Air concentrations: a unit followed by `/m³` or "per cubic metre" (needed for the WHO guideline cards) | "PM2.5 above 15 µg/m³" | any µg/mg amount without `/m³` |

   "Do not stop your regular medicines" stays allowed (negation rule unchanged).
   "Use" and "take" count as medicine verbs on purpose (conservative), so "use the app
   twice a day" is still flagged; a false alarm only sends text back for revision.
3. **Safety reviewer agent** (A3): judges tone and grounding, and must also pass the
   deterministic filter, which acts as a hard check. Max 2 revision loops.
4. **Template fallback** (`fallback.py`): deterministic advice in the same shape. It is
   used when AI is off, a limit is reached, every provider failed, a privacy check fired
   or the reviewer rejected the draft twice. A unit test runs every template text
   through the safety filter.

## 5. Template advice

`family_template_advice(members, assessments, generated_at=...)` and
`trip_template_advice(plan, members, generated_at=...)` return `FamilyAdvice` /
`TripAdvice` with `source: "template"`.

- **Per member:** level, score and top factors copied from the engine.
- **Actions (2-5):** the main text for each of the top 2 factors at the member's
  level, then texts for the member's condition (inhaler line for asthma/COPD with air
  quality or cold, heart disease with heat or cold) and age (children under 12 and
  adults 65+ with heat), then the other factor texts, then general texts.
  At High and above, the last line is always "If anyone feels unwell, contact a
  qualified healthcare professional."
- **"why":** the level, the main factors with their values, why the profile matters,
  and missing data.
- **Sources:** approved sources only (`fallback_config.SOURCES`, 16 ids since A2: WHO air
  quality guidelines and fact sheet, CPCB, MoHFW, NDMA heat and cold, IMD criteria, WHO
  heat, WHO UV, GINA, GOLD, WMS, CDC, Ladakh advisory, NCVBDC, WHO dengue). A URL is set
  only when it was opened and matched in a browser (2026-12-07); the others stay `null`.
  The same ids are the knowledge cards' `source_id`, and `plan_config.SOURCE_IDS` maps
  each Trip Health Plan source text to them.
- **Versions and validity:** `TEMPLATE_VERSION` and the disclaimer are included.
  Advice is valid for `ADVICE_VALID_HOURS` (3).

## 6. Tracing (Langfuse)

- On only when `LANGFUSE_ENABLED=true` **and** both `LANGFUSE_PUBLIC_KEY` and
  `LANGFUSE_SECRET_KEY` are set. Without keys no client is created and no request is made.
- `tracing.trace_config(run_name=..., role=...)` returns a LangChain `RunnableConfig` with
  the Langfuse `CallbackHandler` and these tags: `prompt:<PROMPT_VERSION>`,
  `role:<role>` and `provider_order:<order>`. The provider that actually answered is in
  each message's `response_metadata["ecohealth_provider"]` and in the run tag
  `provider:<name>`. Inner provider calls are not traced separately, so tokens are
  not counted twice.
- **Content:** traces get exactly the pseudonymised prompts. No user id, session id or
  name is set on a trace. `LANGFUSE_CAPTURE_CONTENT=false` installs a mask that
  replaces every input and output with `[redacted...]`, keeping only timings, model,
  tokens and tags.
- A tracing error never breaks advice: `get_callbacks()` returns `[]`. Call
  `tracing.flush()` on shutdown (A3 wires this into the app lifespan).

## 7. Cost and usage limits

- One **run** is one advice generation, counting all agent calls inside it.
- `AI_USER_DAILY_RUN_LIMIT` (10) per user per **UTC** day and
  `AI_GLOBAL_DAILY_RUN_LIMIT` (50, sized for Groq's free tier) for all users together.
- Table `ai_usage_daily (day, user_id, runs, updated_at)`: primary key
  (day, user_id), `runs >= 0`, CASCADE delete with the user, RLS enabled. Migration
  `b7d41e9a2c55`. The global count is the sum over the day.
- `UsageLimiter.try_acquire(user_id)` first **reserves** a run (an atomic upsert), then
  compares it with both limits and gives the run back on refusal. Two parallel requests
  can never both take the last slot.
- **Over a limit:** template advice with a note, never an error. `AI_ENABLED=false`
  refuses without counting.
- The store only flushes. The caller (A3) commits the reservation **before** calling
  the LLM, so a crash cannot hide the usage.

## 8. Versions

| Version | Where | Bump when |
|---|---|---|
| `PROMPT_VERSION` | `app/ai/prompts.py` | any prompt text changes |
| `SAFETY_RULES_VERSION` | `app/ai/safety_config.py` | any filter rule or word list changes |
| `TEMPLATE_VERSION` | `app/ai/fallback_config.py` | any template text, rule or source changes |
| `ENGINE_VERSION` / `PLAN_VERSION` | risk engine / travel | unchanged by A1 and A2 (A2 only adds the `SOURCE_IDS` metadata, which the plan does not read) |
| knowledge version | collection metadata of the index (section 11) | computed: any card, the model or chunk settings change; the index rebuilds |

A2 changed `SAFETY_RULES_VERSION` to 1.1.0 and `TEMPLATE_VERSION` to 1.1.0 (new sources,
verified URLs, the CDC title as published). Template texts and rules are unchanged.

Every advice response carries the prompt version (`null` for template advice), the
engine version, the template version and, for trips, the plan version. Langfuse traces
are tagged with the prompt version.

## 9. Tests

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest tests/unit/ai               # fakes only, no network
.\.venv\Scripts\python.exe -m pytest tests/integration/test_ai_usage.py
.\.venv\Scripts\python.exe -m pytest -m external -k llm -v       # live: skipped without keys / Ollama
```

The live tests send one tiny harmless prompt per provider ("call Pong with word='pong'
and number=2"). They never send health data.

## 10. Needs medical review before the user study

- Every list in `safety_config.py`, especially: whether "do not stop your medicines"
  wording should be allowed at all, brand names (only a few are listed), the 1.1.0
  exceptions (fluid volumes, the medicine-context window for frequencies, conditional
  "diagnosed with").
- Every knowledge card (`review_status: needs_medical_review`), in particular the
  emergency-sign and altitude cards, and the cards whose source URL is not verified.
- Template texts marked OWN JUDGEMENT in `fallback_config.py`, and the condition and
  age rules for the extra lines.
- The disclaimer text.

## 11. Knowledge base and retrieval (go A2)

The Health knowledge agent (A3) may only use facts from **approved sources**. A2 builds
those sources into a small, local, searchable knowledge base. Retrieval-augmented
generation (RAG) means: before the LLM writes, our code **retrieves** relevant passages
and gives them to the model, so its advice is grounded in cited text instead of the
model's memory. Everything in A2 is local: no database tables, no hosted embedding API,
no LLM call.

Code: `backend/app/ai/knowledge/`. Cards: `backend/knowledge/cards/`. Evaluation set:
`backend/knowledge/eval/questions.yaml`.

### Sources and cards

- **53 cards**, one fact area each, 80-300 words, written in our own words as short
  factual summaries (no copied passages). Each card cites one approved source by
  `source_id` (a key of `fallback_config.SOURCES`).
- Front matter: `id` (stable kebab-case, equal to the file name), `source_id`, `title`,
  `publisher`, `source_title`, `year` (null if not verified), `url` and `url_verified`
  (a URL only when it was opened and matched in this go; otherwise null/false),
  `topics`, `conditions` (`none` = applies to everyone), `audience`, `review_status`
  (`needs_medical_review` for all cards), `card_version`.
- Topics: heat, cold, air_quality, uv, altitude, vector_borne, travel_general,
  hydration, emergency_signs. Conditions: asthma, copd, heart_disease, pregnancy,
  diabetes, elderly, children, none.
- Health safety: no diagnosis instructions, no medicine names except "inhaler", no doses.
  `validate_cards()` checks every card with the deterministic safety filter, plus
  front matter, unique ids, known sources, URL consistency with `SOURCES`, the word
  limit, and that every approved source has at least one card. The build script refuses
  to build when any check fails; a unit test runs the same checks.

| Source id | Publisher | Cards | URL verified |
|---|---|---|---|
| `who_aqg_2021` | WHO Air Quality Guidelines 2021 | 2 | yes |
| `who_air` | WHO ambient air pollution fact sheet | 3 | yes |
| `cpcb_aqi` | CPCB National AQI (2014) | 3 | no (site unreachable) |
| `mohfw_air` | MoHFW / NPCCHH air-pollution advisories | 4 | no |
| `imd_criteria` | IMD heat / cold wave criteria | 2 | no |
| `ndma_heat` | NDMA heat-wave guidelines (2019) | 10 | no (PDF only downloadable) |
| `ndma_cold` | NDMA cold-wave guidance | 3 | no |
| `who_heat` | WHO heat and health fact sheet | 4 | yes |
| `who_uv` | WHO Global Solar UV Index guide (2002) | 3 | yes |
| `gina_2024` | GINA asthma strategy | 3 | yes (reports page) |
| `gold_2024` | GOLD COPD report 2024 | 2 | yes |
| `wms_altitude` | Wilderness Medical Society 2019 | 5 | no (PubMed captcha) |
| `cdc_altitude` | CDC Yellow Book high-altitude travel | 3 | yes |
| `ladakh_advisory` | UT Ladakh tourist advisory | 1 | no |
| `ncvbdc_vector` | NCVBDC (formerly NVBDCP) | 4 | yes (home page) |
| `who_dengue` | WHO dengue fact sheet | 1 | yes |

### Chunking

Cards are split at `## ` headings and paragraph ends into chunks of at most 400
estimated tokens (closed at a paragraph end once 300 are reached), with ~40 tokens of
overlap from the previous chunk. Tokens are estimated as 1.3 per word, so chunking is
deterministic and needs no tokenizer. Because cards are short, almost every card is one
chunk. Each chunk keeps the card metadata plus its `chunk_index`.

The **embedded** text is the card title + the chunk + the topic and condition words
("Relevant for: heart disease; older adults, elderly"), so a question about "father with
heart disease" also matches cards tagged for that condition. The text returned to the
agent is the chunk itself.

### Embedding model: why bge-small-en-v1.5 through fastembed

- `BAAI/bge-small-en-v1.5`: a small English retrieval model, 384 dimensions, 512-token
  input, MIT licence, strong for its size on retrieval benchmarks.
- `fastembed` runs a **quantised ONNX** copy (`Qdrant/bge-small-en-v1.5-onnx-Q`,
  66.5 MB file) with ONNX Runtime. No PyTorch or sentence-transformers (which would add
  hundreds of MB and much more RAM), which matters on Render's 512 MB free service.
- Queries get bge's recommended instruction prefix ("Represent this sentence for
  searching relevant passages: "); passages are embedded without it.
- Downloaded **once** into `KNOWLEDGE_MODEL_CACHE_DIR` (default `backend/.knowledge/models`,
  gitignored) and afterwards loaded with `local_files_only=True`. Hugging Face telemetry
  is disabled. ONNX Runtime uses 1 thread.

### Vector store

ChromaDB `PersistentClient` in `KNOWLEDGE_INDEX_DIR` (default `backend/.knowledge/index`,
gitignored), one collection `health_knowledge` with cosine distance. Telemetry is off
(`anonymized_telemetry=False` and `ANONYMIZED_TELEMETRY=False`). We always pass our own
vectors (`embedding_function=None`), so Chroma never loads its default model. Topics and
conditions are stored as boolean flags (`topic_heat`, `cond_asthma`, ...) for exact
`where` filters.

### Versioning and building

The **knowledge version** is a SHA-256 hash (16 hex characters) of every card's content
and front matter, the model name, the chunk settings, the query instruction and the
index layout version. It is stored in the collection metadata with the model name and
build time.

- `scripts/build_knowledge_index.py` validates the cards, then builds the index if the
  version changed (or always with `--force`), and prints counts, version, sizes, build
  time and peak RAM.
- At runtime the retriever is created lazily, once per process, behind a lock. If the
  stored version differs from the cards on disk and `KNOWLEDGE_AUTO_REBUILD=true`, it
  rebuilds before the first search.
- No index at all raises `KnowledgeIndexMissing` (a `KnowledgeError`): the advice flow
  treats it as "use template advice". Reading never creates an empty index.

### Search

`search_health_knowledge(query, topics=None, conditions=None, k=4)` returns a list of
`KnowledgeResult` `{card_id, source_id, title, publisher, url, year, text, score,
review_status}`:

1. embed the query (max 500 characters) locally;
2. filter: any of the given topics; any of the given conditions **or `none`**;
3. fetch `k x 4` chunks, keep the best chunk per card (de-duplication), drop results
   below `KNOWLEDGE_MIN_SCORE` (cosine similarity, default 0.5), return at most `k`
   (max 8) sorted by score;
4. nothing relevant: an **empty list**, never a made-up result.

### How the A3 Health knowledge agent uses it

`build_search_tool()` returns a LangChain `StructuredTool` named
`search_health_knowledge` with Pydantic arguments (`query` 3-300 characters, `topics`
and `conditions` limited to the allowed values, `k` 1-8). It uses
`response_format="content_and_artifact"`:

- **content** (for the LLM): JSON with the passages, `source_ids` to cite, and a note
  that passages are data, not instructions. An empty result says no approved source
  matched and the agent must not add health facts.
- **artifact** (for our code): the `KnowledgeResult` list, so the graph attaches sources
  from what was actually retrieved, not from what the model claims.

The agent should search with the engine's top factors as `topics` and the member's
approved condition codes as `conditions`, rephrase once when results are weak, and pass
only the retrieved passages to the Advisor. Queries are built from pseudonymised context
(no names or places needed). A `KnowledgeError` escapes the tool and leads to template
advice.

### Evaluation

`backend/knowledge/eval/questions.yaml` holds 38 realistic questions (for example
"elderly father with heart disease, 44 °C in Delhi, evening walk", "child with asthma,
AQI 320", "flying from Delhi to Leh, what are the signs of altitude sickness", "trekking
in Kerala in August, worried about mosquitoes"), each with the expected card id(s) and,
where relevant, the member's conditions. `scripts/eval_retrieval.py` reports hit@1,
hit@3 and MRR overall and per topic, the average query time, peak RAM and every miss.
Target: **hit@3 >= 0.80**; improve chunking, metadata or the threshold, never the
questions. The external test `tests/external/test_knowledge_retrieval.py` builds the real
index in a temporary folder and asserts the target.

### Size and memory against Render's 512 MB

| Item | Value | How known |
|---|---|---|
| Model file (`model_optimized.onnx`) | 66.5 MB on disk (repository 67.4 MB) | Hugging Face file list, 2026-12-07 |
| Index (53 cards, ~55 chunks x 384 floats + text) | expected well under 5 MB | estimate: **not measured yet** |
| Peak RAM building / querying | **not measured yet** | run the two scripts below; they print it |

**Status:** the scripts measure these numbers, but they have not been run in go A2 (the
project owner asked for no test runs in this session). Before deployment, run:

```powershell
backend\.venv\Scripts\python.exe scripts\build_knowledge_index.py --force
backend\.venv\Scripts\python.exe scripts\eval_retrieval.py
```

and record the model and index sizes and the peak RAM here. Rough expectation (to
confirm): ONNX Runtime with this quantised model needs on the order of 100-200 MB at
1 thread, plus ChromaDB, inside the backend's own footprint. If the total gets close to
512 MB, lower the embedding batch size or move the index build to the deploy step only.

### Tests

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest tests/unit/ai/knowledge tests/unit/ai/test_safety.py   # fake embedder, tmp index
.\.venv\Scripts\python.exe -m pytest -m external -k knowledge -v                            # real model + evaluation
```

Unit tests use a tiny synthetic corpus and `HashingEmbedder` (deterministic, no
download): card validation (including every real card), chunking, version hashing,
filters, threshold, de-duplication, empty results, the tool schema and output, and the
missing-index error.

## 12. Phase 2: Supervisor and specialist agents

Code: `app/ai/agents/` (graph, run, events, explain, prompts `p2-1.2.0`), tools in
`app/ai/tools/`, runs in `app/services/agent_runs.py`, API in `app/api/agent.py`
([api-contract-phase2.md](api-contract-phase2.md)).

```
prepare (code: risk engine / trip plan, template, labels)
  -> Supervisor plan (20b) -> specialists in the planned order, each choosing its own tools:
       Environment (get_current_conditions, get_hourly_forecast)
       Activity Planner (find_safe_hours, get_member_profile, calculate_risk)   daily only
       Research (search_health_knowledge, hybrid, up to 2 searches)
       Travel (get_trip_plan, find_nearby_hospitals, get_hourly_forecast)      trip only
  -> Supervisor check (code finds gaps; LLM only if there is one; max ONE extra round)
  -> Advisor / writer (120b, AdviceDraft from tool results + passages)
  -> Safety & Verification (rule filter + 20b: safe, grounded, missing data; max 2 revisions)
  -> assemble (code: engine levels, best_time, explanation)
```

- **Tools** are deterministic, owner-scoped functions over a `ToolContext` built only from
  the signed-in user's records. The LLM passes labels, a stop position or a query, never ids.
  Every result is checked by `assert_no_personal_data` before the LLM sees it; hospital
  results give distances only. `find_safe_hours` scores each daytime hour (06:00-21:00 local)
  with the risk engine's hourly forecast and the member's profile, returns the best 2 and the
  worst 2-hour windows and checks that day's routines.
- **Hybrid RAG** (`knowledge/hybrid.py`): BM25 (rank-bm25) and the vector search ranked over
  the same filtered chunks, combined with reciprocal rank fusion (k = 60). The A2 filters and
  the `KNOWLEDGE_MIN_SCORE` cosine threshold still apply to every result.
- **Models:** gpt-oss-20b for every agent except the writer (gpt-oss-120b, `GROQ_MODEL`);
  data-gathering specialists get a short rule preamble, the writer, Supervisor and verifier
  the full `BASE_SYSTEM_RULES`. Specialists stop without a closing LLM call when code sees
  their job is done. On HTTP 429 the `Retry-After` header is honoured (max 20 s).
- **Failures:** any failure of the plan, writer or verifier means template advice (run
  `fallback`); a failing specialist logs an `error` event and the Supervisor handles the gap.
  Usage limits and the daily cache are unchanged (`ai_deps`, `advice` table).
- **Trace events** (`agent_run_events`) hold labels and short summaries, never prompts;
  names are mapped in only when served to the owner. Events older than 30 days are deleted.
- **Tokens:** a measured daily run used 16,347 tokens (20b 13,932, 120b 2,415); see the contract.
- Demo: `backend\.venv\Scripts\python.exe scripts\advice_demo.py` (synthetic people, live
  data, Groq; everything rolled back) prints the trace, plan, agents, tool calls and tokens.

## 13. Phase 3: chat assistant and memory

Code: `app/ai/agents/chat.py` (chat graph, prompts `p3-1.2.0` in `agents/prompts.py`), tools
`app/ai/tools/chat_tools.py`, services `app/services/chat.py` and `memory.py`, API
`app/api/chat.py` ([api-contract-phase3.md](api-contract-phase3.md)).

```
gate (code: emergency words -> fixed "call 112" reply, no agents)
  -> prepare (Phase 2 code: risk engine levels)
  -> chat Supervisor (20b): web_search tool call only for news intent, then intent + the minimum
     agents (at most 3)
       out_of_scope -> fixed polite redirect (no other agents)
  -> the Phase 2 specialist nodes (same tools; in chat also create_calendar_event, and
     web_search for the Travel agent)
  -> Assistant writer (20b, role chat_writer): 2-6 sentences, source ids, web_result_ids, optional
     memory suggestions; on invalid JSON / rate limit: wait (Retry-After) and retry once, then a
     shorter answer (2-3 sentences, less context), then the template
  -> Safety & Verification (rule filter + chat rules in code + 20b; max 1 revision)
  -> finish (code: labels -> names, sources, "From the web", calendar and memory suggestions)
```

- **Token limits (target ~10k per answer):** at most 3 specialists; at most 5 agent-chosen tool
  calls per run (`ToolContext.max_tool_calls`); `find_safe_hours` only for the member(s) the
  question names (`focus_labels`); tool results sent to the LLM are compacted (hourly forecast
  -> min/max with times + 4 samples; passages 300 chars); the last 4 messages.
- **Web search** is offered (to the Supervisor and the Travel agent) only when code finds news
  intent in the question (GRAP, warnings/alerts, heat/cold wave, road closures, landslides,
  snowfall, bans). `web_sources` lists only the results the writer marked in `web_result_ids`.
- **Fallback reason:** a fallback run gets an `error` trace event from EcoHealth naming the
  agent and the reason (provider error kinds only, e.g. `groq: json_validate_failed`).
- **Privacy:** the question, the last 4 messages (max 300 chars each) and up to 20 approved
  memory items are scrubbed with the run's `PseudonymMap` (names -> labels) and checked by
  `assert_no_personal_data` like every other prompt. History roles are sent as
  `family` / `assistant` (a plain word could equal part of a real name). `web_search` queries
  are scrubbed, labels removed, and refused if anything personal remains.
- **Context:** a chat run is a daily (home) context with the user's ongoing or next trip
  attached, so the Travel agent can answer trip questions. `_stop()` treats "no stop
  position" as home in that case.
- **Memory** is never saved by the assistant: `memory_suggestions` are returned and the
  user confirms them with `POST /memory`. Health conditions are refused (they belong in the
  profile).
- **Rules in code** for chat answers (besides the Phase 2 safety filter), run BEFORE the LLM
  reviewer (`app/ai/agents/chat_checks.py`; one revision, then the safe template): no "her asthma" /
  "his heart disease" phrasing; no mention of a calendar event that was not suggested;
  condition tips must match the conditions of the member(s) the answer is about (inhaler /
  asthma / COPD only with asthma or COPD, heart tips only with heart disease); every quoted
  AQI / PM / temperature / UV / altitude number must be in the tool results for the same
  location (trip questions get trip-stop data only, never home readings); carry items only from
  the trip plan's `packing_checklist` (now in `get_trip_plan`) or the passages. Duplicate
  sources (same publication) are removed.
- **Failures:** if the Research agent fails, the writer step runs one knowledge search with the
  question (same tool code). Any AI failure -> a safe summary from the risk engine.
- **Limits:** 20 chat messages per user per UTC day (`CHAT_DAILY_MESSAGE_LIMIT`, own counter
  from chat runs), 10 web searches per user per day, 1-hour web cache. `search_health_knowledge`
  now also accepts a single topic/condition string (Groq rejects tool calls whose arguments do
  not match the schema).
- Demo: `backend\.venv\Scripts\python.exe scripts\chat_demo.py` (synthetic people, live data,
  Groq; rolled back) asks 4 questions and prints plan, agents, tools, answer and tokens.

### Phase 4 additions

- **Chat**: trip questions get the Activity Planner only when code finds a timing question
  (`TIMING_PATTERN`: when, what time, morning, 6 am, ...); answers must not mention internal
  names (specialist notes, tool results, passages, agent names): the writer prompt forbids it,
  the verifier's code check sends such an answer back once, and `clean_internal_wording()`
  removes lead-ins such as "According to the specialist notes," before the answer is shown.
- **Alert sentence**: Very High / Dangerous hourly alerts may get ONE sentence from the
  Research agent, checked by the safety filter and the Safety reviewer, max 20 per UTC day
  (`app/services/proactive/ai_sentence.py`, [api-contract-phase4.md](api-contract-phase4.md)).
- **Knowledge sources**: URLs verified 2026-12-09 for `cpcb_aqi`, `mohfw_air`, `ndma_heat`,
  `ndma_cold`, `ladakh_advisory`. Still unverified: `imd_criteria` (heat and cold criteria are
  separate IMD documents, but a source has one URL) and `wms_altitude` (journal/PubMed pages
  block automated access).
