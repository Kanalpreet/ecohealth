# EcoHealth

**A multi-agent climate-health intelligence platform.** EcoHealth combines live environmental
data, a personalised and deterministic risk engine, and AI-assisted guidance to give a family
clear, day-to-day awareness of how air pollution, heat, cold, UV and altitude may affect each
member — at home and when travelling.

Final-year B.Tech project.

| | |
|---|---|
| **Live app** | `https://<your-app>.vercel.app` (frontend, Vercel) |
| **API** | `https://<your-api>.onrender.com` (backend, Render) · health check: `/health/db` |

> **Health-awareness disclaimer.** EcoHealth is a risk-awareness tool, not medical advice. Its
> scores come from environmental data and simplified thresholds and are **not clinically validated
> predictions**. It does not diagnose, prescribe or say that any activity is medically safe. In an
> emergency, or if you feel unwell, contact a doctor or local emergency services.

---

## Contents

1. [What it does](#what-it-does)
2. [Architecture](#architecture)
3. [Deterministic risk engine vs. LLM guidance](#deterministic-risk-engine-vs-llm-guidance)
4. [The multi-agent workflow (LangGraph)](#the-multi-agent-workflow-langgraph)
5. [Health knowledge base and hybrid RAG](#health-knowledge-base-and-hybrid-rag)
6. [Environmental data and caching](#environmental-data-and-caching)
7. [Safety layers](#safety-layers)
8. [Testing and evaluation](#testing-and-evaluation)
9. [Implementation status](#implementation-status)
10. [Tech stack](#tech-stack)
11. [Run locally](#run-locally)
12. [Deployment](#deployment)
13. [Documentation](#documentation)
14. [Team](#team)

---

## What it does

| Home Mode | Travel Mode |
|---|---|
| Build a family profile: age, relation, health conditions (e.g. asthma, COPD, heart disease, diabetes) and daily routines. | Create a trip with a destination, dates and the family members travelling. |
| See each member's **Climate Health Score (0–100)** and level (Low · Moderate · High · Very High · Dangerous) for the home location, with the factors behind it. | Get a **Trip Health Plan**: the same risk engine in a travel context, where **altitude** also counts. |
| Hourly forecast with **lower-risk time windows** and checks of each member's routines against the forecast. | Per-traveller packing suggestions and warnings, with nearby hospitals at the destination. |
| **AI advice of the day** with its sources, and a "View AI steps" replay of what the agents did. | AI trip advice from the same multi-agent workflow (with the Travel specialist). |
| **Ask EcoHealth** chat assistant: answers grounded in the knowledge base; it can suggest a calendar event (`.ics`) and memories that are saved only when the user agrees. | Risk map of the area and an emergency card. |
| Alerts when a member's risk rises (hourly job, deduplicated, per-user daily limit). | Trip-related alerts use the same alert service. |

---

## Architecture

```
Browser (React SPA on Vercel)
   │  HTTPS + CORS, JWT access token in memory, refresh token in an httpOnly cookie
   ▼
FastAPI backend (Render)
   ├── Auth (own JWT + Argon2id, rotating refresh tokens)
   ├── Environment service ── Open-Meteo, OpenAQ v3 ── env_cache (grid cells, Supabase)
   ├── Risk engine (deterministic Python, versioned thresholds)
   ├── Travel planner (deterministic Trip Health Plan)
   ├── AI layer (LangGraph agents, hybrid RAG, safety filter, template fallback)
   └── Alerts (hourly job via GitHub Actions → POST /internal/run-alerts)
   ▼
Supabase PostgreSQL (SQLAlchemy 2 + Alembic migrations)
```

---

## Deterministic risk engine vs. LLM guidance

This separation is the core design rule of the project: **the numbers come from code; the words
can come from an LLM.**

| | Deterministic risk engine | LLM-generated guidance |
|---|---|---|
| **What it produces** | Climate Health Score (0–100), level, factor sub-scores, lower-risk hourly windows, routine checks, Trip Health Plan | Plain-language explanation and practical suggestions written around the engine's results |
| **How** | Pure Python (`backend/app/services/risk/`), every threshold in `risk_config.py` with its source; `ENGINE_VERSION` (currently 1.3.0) is bumped whenever a value changes | LangGraph agents calling tools; the writer may only use tool results and retrieved knowledge passages |
| **Personalisation** | Age group, health conditions (condition multipliers) and sensitivity | Uses pseudonymised context only (labels such as "Member A"; no names, ids or coordinates are sent to the LLM) |
| **Missing data** | A factor whose input is missing is **excluded and reported**, never scored as 0 | The verifier checks that missing data is mentioned rather than invented |
| **If AI is unavailable** | Unaffected | Replaced by deterministic **template advice** |

The LLM never computes or changes a score or level. The final advice is assembled in code with the
engine's levels, so an AI text cannot contradict them, and the safety filter rejects text whose
stated level disagrees with the engine.

---

## The multi-agent workflow (LangGraph)

A **Supervisor** plans which **specialists** are needed; each specialist runs its own tool loop;
a **Writer** drafts the advice; a **Verifier** reviews it. All nodes share one typed workflow state
(`AgentState` in `backend/app/ai/agents/graph.py`: people, plan, queue, tool results, draft,
review problems, revision count, missing data, result).

```mermaid
flowchart TD
    A[prepare<br/><i>code: risk engine / trip plan,<br/>template advice, labels</i>] --> B[Supervisor: plan<br/><i>LLM picks specialists and order</i>]
    B --> C{dispatch}
    C --> E[Environment specialist]
    C --> P[Activity specialist]
    C --> R[Research specialist]
    C --> T[Travel specialist]
    E & P & R & T --> C
    C --> S[Supervisor: check<br/><i>code finds gaps; may ask one<br/>specialist for one more round</i>]
    S --> W[Writer<br/><i>LLM drafts from tool results<br/>and passages only</i>]
    W --> V[Verifier<br/><i>rule-based safety filter + LLM review</i>]
    V -- problems, up to 2 revisions --> W
    V -- approved --> Z[assemble<br/><i>code: engine levels, best time,<br/>explanation, sources</i>]
    V -- still failing / AI error --> F[Template advice<br/><i>deterministic fallback</i>]
```

### Specialist responsibilities

| Agent | Responsibility | Tools it may call (deterministic code) |
|---|---|---|
| **Supervisor** | Plans which specialists run and in what order; checks for gaps afterwards and may request one extra round | — |
| **Environment specialist** | Current conditions and hourly forecast for the location | `get_current_conditions`, `get_hourly_forecast` |
| **Activity specialist** (activity planner) | Lower-risk hours, member profiles, risk calculations; in chat, calendar events | `find_safe_hours`, `get_member_profile`, `calculate_risk` · chat: `create_calendar_event` |
| **Research specialist** | Finds approved health passages for the question | `search_health_knowledge` (hybrid RAG) |
| **Travel specialist** | Trip Health Plan, nearby hospitals, destination forecast; in chat, optional web search | `get_trip_plan`, `find_nearby_hospitals`, `get_hourly_forecast` · chat: `web_search` (only if a Tavily key is set), `create_calendar_event` |
| **Writer** | Drafts the advice from tool results and retrieved passages only | — |
| **Verifier** | Rule-based safety filter, then an LLM review (safe, grounded, missing data handled) | — |

Specialists run at most 2–3 tool rounds with a per-round call limit. Every step is recorded as a
trace event, streamed to the browser (Server-Sent Events) and shown as **"View AI steps"**.

**LLM providers:** Groq first, then Gemini, then a local Ollama model, with retries
(`get_chat_model(role)`). If none is available the run ends with template advice (status
`fallback`). Daily AI usage limits are stored per user. Langfuse tracing is optional.

---

## Health knowledge base and hybrid RAG

- **53 curated knowledge cards** in `backend/knowledge/cards/` (Markdown with front matter). Each
  card is **written by the team as a short summary of a named public source** (e.g. WHO, MoHFW,
  CPCB, GINA, GOLD, CDC) and stores that source's publisher, title and URL, its topics and
  conditions. All 53 cards are currently marked `review_status: needs_medical_review`.
- The RAG system searches **these local cards**, not the original documents. The sources shown
  with an answer are the publications the matching cards summarise.
- **Hybrid retrieval:** a vector search (fastembed `BAAI/bge-small-en-v1.5`, local ONNX, stored in
  ChromaDB) and a **BM25** keyword search (good for exact terms like "COPD", "PM2.5", "AMS") are
  merged with reciprocal rank fusion. Topic and condition filters apply, there is at most one result
  per card, and passages below a minimum similarity are never returned.
- The index is rebuilt from the cards at deploy time (`scripts/build_knowledge_index.py`).

---

## Environmental data and caching

- **Sources:** Open-Meteo (weather, air quality, elevation; no key) and OpenAQ v3 ground stations
  (optional key). NASA FIRMS / fire data is not used.
- **Grid-cell caching:** results are cached per provider per **0.05° grid cell** in the `env_cache`
  table, with per-provider time-to-live values. If a provider fails, recent cached data is served
  as **stale** instead of failing.
- Every snapshot states, per provider, whether its data is `live`, `cache` or `stale`, and the UI
  shows this.

---

## Safety layers

1. **Deterministic scores**: the LLM never computes the Climate Health Score.
2. **Pseudonymised context**: the LLM sees labels, not names, ids or coordinates.
3. **Rule-based safety filter** (`backend/app/ai/safety.py`, rules in `safety_config.py`). It
   blocks medicine doses, medicine names (except "inhaler"), diagnoses, advice to change medication,
   percentages presented as measurements, and any risk level that contradicts the engine. Any
   violation sends the draft back.
4. **LLM verification**: checks that the draft is grounded in the passages and handles missing data.
5. **Iterative revisions**: the Writer gets the problems back, up to 2 revisions.
6. **Deterministic fallback guidance**: if the draft still fails, or no LLM is available, the user
   gets template advice built from the engine's results.
7. **Disclaimer** on every risk response and advice card.

---

## Testing and evaluation

Counts collected with `pytest --collect-only` on `main`:

| Suite | Tests | What it covers |
|---|---:|---|
| Unit (`-m unit`) | **850** | Risk engine, safety filter, agents (with a fake chat model), RAG, caching, auth, API. No database needed. |
| Integration (`-m integration`) | **116** | Real Supabase PostgreSQL, rolled back after each test |
| External (`-m external`) | **12** | Live third-party APIs (skipped when offline or no key) |

- **Property-based testing** (Hypothesis, `tests/unit/risk/test_properties.py`): checks risk
  engine rules that must hold for any input over wide ranges of PM2.5, PM10, temperature, humidity,
  UV, elevation, age, sensitivity and conditions.
- **Retrieval evaluation:** `scripts/eval_retrieval.py` runs **38 questions**
  (`backend/knowledge/eval/questions.yaml`) against the index. It reports hit@1, hit@3 and MRR,
  overall and per topic (target: hit@3 ≥ 0.80), and runs fully locally.
- Frontend: ESLint and a Playwright end-to-end and accessibility test (`npm run test:e2e`).

---

## Implementation status

| Area | Backend | Frontend |
|---|---|---|
| Auth, family members, routines, home location | ✅ | ✅ |
| Risk scores, hourly windows, family risk, emergency card | ✅ | ✅ |
| AI advice of the day + "View AI steps" | ✅ | ✅ |
| Ask EcoHealth chat, sources, `.ics` calendar event | ✅ | ✅ |
| Travel Mode: trips, Trip Health Plan, hospitals, trip AI advice | ✅ | ✅ |
| Alerts (hourly job, alert list, alert settings) | ✅ | ✅ |
| Saving a suggested memory from chat | ✅ | ✅ |
| Viewing and deleting saved memories | ✅ | ⏳ not in the UI yet (temporarily removed from Settings) |
| Web push notifications (`/push/*`, VAPID) | ✅ | ⏳ not wired (no subscription in the browser yet) |
| Today's outlook (`GET /dashboard/outlook`) | ✅ | ⏳ not used by the UI yet |
| Email alerts | ❌ planned | ❌ |

---

## Tech stack

- **Backend:** Python 3.12, FastAPI, Pydantic Settings, SQLAlchemy 2.x, Psycopg 3, Alembic, Supabase PostgreSQL
- **AI:** LangGraph, Groq / Gemini / Ollama, fastembed + ChromaDB + BM25 (`rank-bm25`), optional Langfuse
- **Frontend:** Vite, React (JavaScript), Tailwind CSS, TanStack Query, React Router, MapLibre
- **Testing:** pytest, Hypothesis, Playwright
- **Hosting:** Render (backend), Vercel (frontend), Supabase (database), GitHub Actions (hourly alerts)

---

## Run locally

### Backend (Windows PowerShell)

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env          # fill in DATABASE_URL (Supabase Session Pooler, port 5432), JWT_SECRET_KEY, API keys
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\python.exe -m uvicorn main:app --reload   # http://127.0.0.1:8000/health/db
```

Build the knowledge index once (from the repo root):

```powershell
backend\.venv\Scripts\python.exe scripts\build_knowledge_index.py
```

Tests:

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -m unit          # no database needed
.\.venv\Scripts\python.exe -m pytest -m integration   # real Supabase, rolled back
.\.venv\Scripts\python.exe -m pytest -m external      # live third-party APIs
```

Demos (from the repo root): `scripts\fetch_environment.py` (live vs. cached data),
`scripts\assess_risk.py` (risk engine, no LLM), `scripts\eval_retrieval.py` (RAG evaluation).

### Frontend

Requirements: Node.js 20.19+ (or 22.12+) and the backend on http://localhost:8000.

```powershell
cd frontend
npm install
npm run dev          # http://localhost:5173 (calls the backend through the /api proxy)
npm run lint
npm run build
npm run test:e2e     # first time: npx playwright install chromium
```

No frontend env file is needed for development. To use another backend, set `DEV_API_TARGET` in
`frontend/.env.local`.

---

## Deployment

**Backend on Render** (Python web service, repo root):

| Setting | Value |
|---|---|
| Build command | `bash scripts/render_build.sh` (installs requirements, rebuilds the knowledge index) |
| Start command | `cd backend && uvicorn main:app --host 0.0.0.0 --port $PORT` |
| Health check path | `/health/db` |
| Environment | `APP_ENV=production`, `CORS_ORIGINS=<exact Vercel URL>`, `REFRESH_COOKIE_PATH=/auth`, `DATABASE_URL`, `JWT_SECRET_KEY`, LLM/API keys |

Run `alembic upgrade head` against the database when the schema changes.

**Frontend on Vercel:** root directory `frontend`, Vite preset, environment variable
`VITE_API_BASE_URL=<Render URL>` (read at build time).

**Hourly alerts:** [.github/workflows/hourly-alerts.yml](.github/workflows/hourly-alerts.yml) calls
`POST /internal/run-alerts` every hour. Add the repository secrets `BACKEND_URL` (no trailing
slash) and `ALERTS_CRON_SECRET` (same value as on the backend). Generate the secret and VAPID keys
with `scripts/generate_vapid_keys.py`. Details: [docs/api-contract-phase4.md](docs/api-contract-phase4.md).

> The refresh cookie goes from the Vercel site to the Render API, so browsers that block
> third-party cookies (Safari / iPhone, Chrome Incognito) log the user out on reload. See
> [docs/frontend.md](docs/frontend.md) §2 for the same-origin proxy alternative.

---

## Documentation

Engineering policy: [design.md](design.md). Technical docs in [docs/](docs/):
[ai.md](docs/ai.md) · [risk-engine.md](docs/risk-engine.md) · [environment-data.md](docs/environment-data.md) ·
[caching.md](docs/caching.md) · [travel.md](docs/travel.md) · [alerts.md](docs/alerts.md) ·
[auth.md](docs/auth.md) · [database.md](docs/database.md) · [data-model.md](docs/data-model.md) ·
[configuration.md](docs/configuration.md) · [frontend.md](docs/frontend.md) · [free-tier.md](docs/free-tier.md) ·
API contracts: [advice](docs/api-contract-advice.md), [phase 1](docs/api-contract-phase1.md),
[phase 2](docs/api-contract-phase2.md), [phase 3](docs/api-contract-phase3.md),
[phase 4](docs/api-contract-phase4.md), [trips & alerts](docs/api-contract-trips-alerts.md).

---

