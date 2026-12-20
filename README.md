<div align="center">

# EcoHealth

**A multi-agent AI platform that transforms environmental data into personalized climate-health
risk forecasts and guidance for families at home and on the move.**

<<<<<<< HEAD
![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=flat-square&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-1C3C3C?style=flat-square&logo=langchain&logoColor=white)
![Groq](https://img.shields.io/badge/Groq-F55036?style=flat-square)
![ChromaDB](https://img.shields.io/badge/ChromaDB-FF6446?style=flat-square)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?style=flat-square&logo=postgresql&logoColor=white)
![Supabase](https://img.shields.io/badge/Supabase-3FCF8E?style=flat-square&logo=supabase&logoColor=white)
![React](https://img.shields.io/badge/React-20232A?style=flat-square&logo=react&logoColor=61DAFB)

[What it is](#what-it-is) ·
[Capabilities](#key-capabilities) ·
[AI architecture](#multi-agent-architecture) ·
[Engineering decisions](#key-engineering-decisions) ·
[Testing](#testing-and-evaluation) ·
[Getting started](#getting-started)
=======
| | |
|---|---|
| **Live app** | `https://<your-app>.vercel.app` (frontend, Vercel) |
| **API** | `https://<your-api>.onrender.com` (backend, Render) · health check: `/health/db` |
>>>>>>> 1c9e55b820a9bd349bfdb75ed92fb15c06e4d2af

</div>

<br>

<p align="center">
  <img src="docs/assets/architecture.svg" alt="EcoHealth system architecture: React SPA, FastAPI backend, deterministic risk engine with grid-cell cached environmental data, LangGraph supervisor with four specialist agents, writer and verifier, hybrid RAG over knowledge cards, and Supabase PostgreSQL" width="100%">
</p>

## What it is

Air pollution, heat, cold, UV and altitude affect people differently: a child with asthma, an
older parent with heart disease and a healthy adult face different risks on the same day.
EcoHealth combines live environmental data with each family member's profile. A **deterministic
risk engine** turns that into a 0–100 Climate Health Score and lower-risk time windows. A
**LangGraph multi-agent workflow** then explains the result in plain language, grounded in a
curated health knowledge base and checked by a safety reviewer before anyone sees it.

## Home Mode vs Travel Mode

| Home Mode | Travel Mode |
|---|---|
| Family profiles with ages, conditions and daily routines | Trips with destination, dates and travelling members |
| Climate Health Score and level per member at the home location | Trip Health Plan from the same engine, with altitude included |
| Hourly forecast with lower-risk windows and routine checks | Per-traveller packing suggestions and warnings |
| Daily AI advice with sources and a replay of the agent steps | AI trip advice from the same multi-agent workflow |
| Chat assistant, calendar export (`.ics`) and in-app risk alerts | Nearby hospitals, risk map and emergency card |

## Key capabilities

| Capability | Implementation |
|---|---|
| **Multi-Agent AI** | LangGraph supervisor orchestrating four tool-using specialists, a writer and a verifier over a shared typed state |
| **Personalized Risk Scoring** | Deterministic Python engine: factor sub-scores, condition multipliers, age group and sensitivity, versioned thresholds |
| **Hybrid RAG** | ChromaDB vector search (local `bge-small-en-v1.5` embeddings) + BM25, merged with reciprocal rank fusion and topic/condition filters |
| **Explainable Assessments** | Each score lists its contributing factors and any missing data; the agent trace streams to the UI over SSE |
| **AI Guardrails** | Rule-based safety filter + LLM verification, at most two revisions, deterministic template fallback; pseudonymised LLM context |
| **Environmental Intelligence** | Open-Meteo and OpenAQ v3, cached per 0.05° grid cell, with each provider's data labelled `live`, `cache` or `stale` |
| **Conversational AI** | Chat on the same agent graph, with source citations, calendar events and user-approved memories |
| **Travel Intelligence** | Trip Health Plan reusing the risk engine in a travel context, with altitude and OpenStreetMap hospital lookup |

## Multi-agent architecture

```mermaid
flowchart LR
    P[prepare<br/>risk engine + template] --> S[Supervisor<br/>plan]
    S --> SP[Specialists<br/>tool loops]
    SP --> C[Supervisor<br/>gap check]
    C --> W[Writer]
    W --> V{Verifier}
    V -- revise, max 2 --> W
    V -- approved --> A[Assemble<br/>engine levels + sources]
    V -- fails / no LLM --> F[Template fallback]
```

| Agent | Responsibility | Tools (deterministic code) |
|---|---|---|
| **Supervisor** | Chooses which specialists run and in what order; finds gaps and may request one extra round | — |
| **Environment** | Current conditions and hourly forecast | `get_current_conditions`, `get_hourly_forecast` |
| **Activity** | Lower-risk hours, member profiles, risk calculation | `find_safe_hours`, `get_member_profile`, `calculate_risk` |
| **Research** | Retrieves approved health passages | `search_health_knowledge` |
| **Travel** | Trip Health Plan, hospitals, destination forecast | `get_trip_plan`, `find_nearby_hospitals`, `get_hourly_forecast` |
| **Writer** | Drafts advice only from tool results and retrieved passages | — |
| **Verifier** | Rule-based safety filter, then LLM review for grounding and missing data | — |

All nodes read and write one shared `AgentState` (plan, tool results, draft, review problems,
revision count). LLM calls go through a resilient chain of Groq, then Gemini, then Ollama. If no
provider is available, or a draft still fails after two revisions, the user receives template
advice built from the engine's results. Details: [docs/ai.md](docs/ai.md).

## Key engineering decisions

| Decision | Rationale |
|---|---|
| **Deterministic scoring, separate from LLM generation** | Scores, levels and safe windows come from tested Python with sourced thresholds. The LLM only explains them, and final advice is assembled with the engine's levels. |
| **Hybrid retrieval (BM25 + ChromaDB)** | Vectors match meaning; BM25 matches exact clinical terms such as "COPD", "PM2.5" or "AMS". Rank fusion combines both without score calibration. |
| **Grid-based environmental caching** | Nearby users share one cached result per provider and 0.05° cell, which keeps free-tier APIs within limits. Recent data is served as `stale` when a provider fails. |
| **Rule-based + LLM verification** | Regex rules catch hard failures (doses, medicine names, diagnoses, contradicted risk levels); the LLM reviewer checks safety, grounding and how missing data is handled. |
| **Bounded revisions and template fallback** | At most two rewrite cycles keep latency and cost predictable, and users always get deterministic guidance when AI is unavailable. |

Retrieval searches **53 locally authored knowledge cards** that summarise named public health
sources (e.g. WHO, MoHFW, CPCB, GINA, GOLD, CDC). It does not search the original documents, and
all cards are currently awaiting medical review.

## Technology stack

| Layer | Technologies |
|---|---|
| Backend | Python 3.12, FastAPI, Pydantic Settings, SQLAlchemy 2, Alembic |
| AI | LangGraph, Groq / Gemini / Ollama, fastembed, ChromaDB, rank-bm25, Langfuse (optional) |
| Data | Supabase PostgreSQL, Open-Meteo, OpenAQ v3, OpenStreetMap Overpass |
| Frontend | React (Vite, JavaScript), Tailwind CSS, TanStack Query, React Router, MapLibre |
| Quality | pytest, Hypothesis, Playwright, ESLint |
| Hosting | Render (API), Vercel (frontend), GitHub Actions (hourly alerts job) |

## Testing and evaluation

| Suite | Collected tests | Scope |
|---|---:|---|
| Unit (`-m unit`) | 850 | Risk engine, safety filter, agents with a fake chat model, RAG, caching, auth, API |
| Integration (`-m integration`) | 116 | Real PostgreSQL, rolled back after each test |
| External (`-m external`) | 12 | Live third-party APIs; skipped offline or without keys |
| **Total** | **978** | |

Counts come from `pytest --collect-only`. Risk-engine invariants are also checked with
**Hypothesis property-based tests** across wide input ranges. **Retrieval evaluation**
(`scripts/eval_retrieval.py`) runs 38 queries against the 53-card index and reports Hit@1, Hit@3
and MRR, overall and per topic, fully offline.

## Getting started

<details>
<summary><b>Backend setup</b></summary>

<br>

Requires Python 3.12 and a Supabase PostgreSQL database. Commands are for Windows PowerShell.

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env          # then fill in the values (see Environment variables)
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\python.exe -m uvicorn main:app --reload   # http://127.0.0.1:8000/health/db
```

Build the knowledge index once, from the repository root:

```powershell
backend\.venv\Scripts\python.exe scripts\build_knowledge_index.py
```

</details>

<details>
<summary><b>Frontend setup</b></summary>

<br>

Requires Node.js 20.19+ (or 22.12+) and the backend on `http://localhost:8000`.

```powershell
cd frontend
npm install
npm run dev          # http://localhost:5173, proxies /api to the backend
npm run build        # production build in frontend/dist
```

To use another backend in development, set `DEV_API_TARGET` in `frontend/.env.local`.

</details>

<details>
<summary><b>Environment variables</b></summary>

<br>

All settings are documented in [backend/.env.example](backend/.env.example) and
[docs/configuration.md](docs/configuration.md). Never commit real values.

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | Supabase Session Pooler URL (`postgresql+psycopg://…`, port 5432) |
| `JWT_SECRET_KEY` | Token signing key, at least 32 random characters |
| `GROQ_API_KEY`, `GEMINI_API_KEY` | LLM providers (optional: without them, advice falls back to templates) |
| `OPENAQ_API_KEY` | Optional ground-station data |
| `APP_ENV`, `CORS_ORIGINS`, `REFRESH_COOKIE_PATH` | Production mode, exact frontend origin, refresh-cookie path |
| `ALERTS_CRON_SECRET`, `VAPID_*` | Hourly alerts job and web push keys (`scripts/generate_vapid_keys.py`) |
| `VITE_API_BASE_URL` (frontend) | Backend URL for production builds |

</details>

<details>
<summary><b>Running tests</b></summary>

<br>

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -m unit          # no database needed
.\.venv\Scripts\python.exe -m pytest -m integration   # real database, rolled back
.\.venv\Scripts\python.exe -m pytest -m external      # live third-party APIs
cd ..
backend\.venv\Scripts\python.exe scripts\eval_retrieval.py   # Hit@1, Hit@3, MRR

cd frontend
npm run lint
npm run test:e2e     # first time: npx playwright install chromium
```

</details>

<details>
<summary><b>Deployment configuration</b></summary>

<br>

**Backend (Render, repository root)**

| Setting | Value |
|---|---|
| Build command | `bash scripts/render_build.sh` (installs requirements, rebuilds the knowledge index) |
| Start command | `cd backend && uvicorn main:app --host 0.0.0.0 --port $PORT` |
| Health check | `/health/db` |
| Environment | `APP_ENV=production`, `CORS_ORIGINS=<frontend URL>`, `REFRESH_COOKIE_PATH=/auth`, plus the secrets above |

Run `alembic upgrade head` against the database whenever the schema changes.

**Frontend (Vercel):** root directory `frontend`, Vite preset, `VITE_API_BASE_URL=<backend URL>`.

**Hourly alerts:** [.github/workflows/hourly-alerts.yml](.github/workflows/hourly-alerts.yml) calls
`POST /internal/run-alerts`. It needs the repository secrets `BACKEND_URL` and `ALERTS_CRON_SECRET`.
See [docs/api-contract-phase4.md](docs/api-contract-phase4.md).

</details>

## Current limitations

| Limitation | Impact |
|---|---|
| Cross-site session cookie | The API and frontend are on different domains, so browsers that block third-party cookies (Safari, all iPhone browsers, Chrome Incognito) sign the user out on reload. A same-origin proxy alternative is described in [docs/frontend.md](docs/frontend.md). |
| Backend features not yet in the UI | Browser push notifications, the daily outlook endpoint and managing saved chat memories exist as API endpoints but are not yet exposed in the frontend. |
| Knowledge base review | The 53 knowledge cards have not yet been reviewed by a medical professional. |
| Free-tier services | LLM and API rate limits can delay AI advice; the app then serves template guidance. |

## Contributors

| Name | Role |
|---|---|
| **Kanalpreet Kaur** | Backend & AI Engineering |
| **Lovepreet Saini** | Frontend Development & Design |

## Disclaimer

EcoHealth is a health-awareness tool, not medical advice. Its scores are derived from
environmental data and simplified thresholds; they are **not clinically validated predictions**,
and the app does not diagnose, prescribe or state that any activity is medically safe. In an
emergency, or if you feel unwell, contact a doctor or local emergency services.
