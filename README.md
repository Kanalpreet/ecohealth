<h1 align="center">EcoHealth</h1>

<p align="center">
  <strong>
    A multi-agent AI platform that transforms environmental data into personalized climate-health
    risk forecasts and guidance for families at home and on the move.
  </strong>
</p>

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/Python-3776AB?style=flat-square&logo=python&logoColor=white">
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white">
  <img alt="LangGraph" src="https://img.shields.io/badge/LangGraph-1C3C3C?style=flat-square&logo=langchain&logoColor=white">
  <img alt="Groq" src="https://img.shields.io/badge/Groq-F55036?style=flat-square">
  <img alt="ChromaDB" src="https://img.shields.io/badge/ChromaDB-FF6446?style=flat-square">
  <img alt="PostgreSQL" src="https://img.shields.io/badge/PostgreSQL-4169E1?style=flat-square&logo=postgresql&logoColor=white">
  <img alt="Supabase" src="https://img.shields.io/badge/Supabase-3FCF8E?style=flat-square&logo=supabase&logoColor=white">
  <img alt="React" src="https://img.shields.io/badge/React-20232A?style=flat-square&logo=react&logoColor=61DAFB">
</p>

<p align="center">
  <a href="https://ecohealth-brown.vercel.app"><img alt="Live demo" src="https://img.shields.io/badge/Live_demo-ecohealth--brown.vercel.app-2E7D32?style=for-the-badge&logo=vercel&logoColor=white"></a>
  <a href="https://ecohealth-kwjk.onrender.com/health/db"><img alt="API health check" src="https://img.shields.io/badge/API-health_check-1F4E89?style=for-the-badge&logo=render&logoColor=white"></a>
</p>

<p align="center">
  <a href="#what-it-is">Overview</a> ·
  <a href="#key-capabilities">Capabilities</a> ·
  <a href="#system-architecture">Architecture</a> ·
  <a href="#multi-agent-architecture">AI Workflow</a> ·
  <a href="#technology-stack">Tech Stack</a> ·
  <a href="#testing-and-evaluation">Evaluation</a> ·
  <a href="#getting-started">Getting Started</a> ·
  <a href="#team">Team</a>
</p>

## System architecture

<p align="center">
  <a href="docs/assets/architecture.png">
    <img src="docs/assets/architecture.svg" width="100%"
         alt="EcoHealth system architecture: React client, FastAPI backend, environmental data with grid-cell cache, deterministic risk engine, LangGraph supervisor with four specialists, hybrid RAG over 53 knowledge cards, Groq models with safety rules and LLM verifier, Supabase PostgreSQL">
  </a>
  <br><sub>Click the diagram for the full-resolution image · source: <a href="docs/assets/architecture.py">architecture.py</a></sub>
</p>

## What it is

Weather and air-quality apps show everyone the same readings, but a child with asthma and an
older parent with heart disease face very different risks on the same day. EcoHealth combines
live environmental data with each family member's health profile. A deterministic engine
calculates personal risk estimates, and AI agents explain them as practical, source-backed
guidance for daily routines and trips.

## Home Mode vs Travel Mode

| Home Mode | Travel Mode |
|---|---|
| Family health profiles and routines | Multi-stop trip planning |
| Personal risk score for each member | Risk assessment for each stop |
| Hourly forecasts with lower-risk outdoor windows | Altitude and seasonal climate analysis |
| Routine checks against the forecast | Personalized packing guidance per traveller |
| AI advice and chat assistant with sources | Nearby hospital discovery |

## Key capabilities

| Capability | Implementation |
|---|---|
| **Multi-Agent AI** | A LangGraph supervisor routes each request to the specialists it needs: environment, activity planning, research and travel. |
| **Personalized Risk Scoring** | A deterministic Python engine scores air quality, heat, cold, UV and altitude, adjusted for age, sensitivity and health conditions. |
| **Hybrid RAG** | ChromaDB vector search and BM25 keyword search over 53 curated knowledge cards, merged with reciprocal rank fusion. |
| **Explainable Risk Assessments** | Every score comes with its factor breakdown and any missing data; the agent steps can be replayed live over SSE. |
| **AI Guardrails** | Rule-based safety checks, LLM verification, at most two revisions, and template fallback; names and locations never reach the LLM. |
| **Environmental Intelligence** | Open-Meteo and OpenAQ data, cached per 0.05° grid cell and labelled live, cached or stale. |
| **Conversational AI** | A chat assistant on the same agent graph, with cited sources, calendar export and memories saved only with user approval. |
| **Travel Intelligence** | Trip health plans that reuse the risk engine per stop and add altitude, climate normals and OpenStreetMap hospital lookup. |

## Multi-agent architecture

```mermaid
flowchart LR
    A[Prepare<br/>risk snapshot] --> B[Supervisor<br/>plan]
    B -. only if needed .-> C[Environment]
    B -. only if needed .-> D[Activity]
    B -. only if needed .-> E[Research]
    B -. only if needed .-> F[Travel]
    C & D & E & F --> G[Supervisor<br/>review]
    G --> H[Writer]
    H --> I{Safety rules<br/>+ LLM verifier}
    I -- revise, max 2 --> H
    I -- approved --> J[Final guidance<br/>engine levels + sources]
    I -- still failing --> K[Template fallback]
    A -. AI unavailable .-> K
```

| Agent | Role | Responsibility |
|---|---|---|
| **Supervisor** | Orchestrator | Plans which specialists run, reviews their results for gaps, and may request one extra round |
| **Environment** | Specialist | Current conditions and hourly forecast |
| **Activity** | Specialist | Lower-risk hours, member profiles and risk calculations |
| **Research** | Specialist | Retrieves relevant passages from the knowledge base |
| **Travel** | Specialist | Trip health plan, nearby hospitals and destination forecast |
| **Writer** | Generator | Drafts guidance only from tool results and retrieved passages |
| **Verifier** | Reviewer | Applies deterministic safety rules, then an LLM review for grounding and missing data |

All nodes share one typed LangGraph state. Specialists call deterministic tools, so the numbers
they report come from code. LLM calls go to Groq (GPT-OSS 120B and 20B), with Gemini and Ollama as fallbacks.

## Key engineering decisions

| Engineering decision | Rationale |
|---|---|
| **Deterministic risk scoring** | The Python engine owns every score and level, so results are reproducible and testable. The LLM only explains them and cannot change them. |
| **Hybrid retrieval** | BM25 catches exact terms such as "COPD" or "PM2.5", and vectors catch meaning. Rank fusion combines both lists without calibrating scores. |
| **Grid-based caching** | Nearby requests share one cached result per provider and 0.05° cell, which keeps free-tier APIs within limits and serves stale data when a provider fails. |
| **Multi-layer verification** | Deterministic rules block doses, medicine names, diagnoses and contradicted risk levels. An LLM reviewer then checks grounding. |
| **Bounded revisions and fallbacks** | At most two rewrites keep latency predictable, and template guidance is served whenever generation or verification fails. |
| **Missing-data handling** | Unavailable measurements are left out of the score and reported to the user, never treated as zero. |

Retrieval searches **53 locally authored knowledge cards** that summarise named public health
sources (e.g. WHO, MoHFW, CPCB, GINA, GOLD, CDC), not the original documents. The cards are
pending medical review. Further reading: [risk engine](docs/risk-engine.md) ·
[caching](docs/caching.md) · [AI architecture](docs/ai.md).

## Technology stack

| Layer | Technologies |
|---|---|
| Backend | Python, FastAPI, SQLAlchemy, Alembic |
| AI orchestration | LangGraph, Groq (GPT-OSS), Gemini and Ollama fallbacks |
| Retrieval | FastEmbed, ChromaDB, BM25 |
| Database | PostgreSQL, Supabase |
| Frontend | React, Vite, Tailwind CSS, TanStack Query, MapLibre |
| Environmental APIs | Open-Meteo, OpenAQ, OpenStreetMap Overpass |
| Testing | Pytest, Hypothesis, Playwright |
| Deployment | Render, Vercel, GitHub Actions (hourly alerts) |

## Testing and evaluation

| Metric | Count |
|---|---:|
| Unit tests | 850 |
| Integration tests (real PostgreSQL, rolled back) | 116 |
| External API tests | 12 |
| **Total tests collected** | **978** |
| Retrieval evaluation queries | 38 |

These counts come from `pytest --collect-only`; they are not pass counts. Risk-engine invariants
are also checked with **Hypothesis** property-based tests. Retrieval quality is measured offline
with **Hit@1, Hit@3 and Mean Reciprocal Rank (MRR)** over the 38 labelled queries
(`scripts/eval_retrieval.py`).

## Getting started

<details>
<summary><strong>Prerequisites</strong></summary>

<br>

- Python 3.12 and Node.js 20.19+ (or 22.12+)
- A Supabase PostgreSQL database (Session Pooler URL, port 5432)
- Optional: Groq or Gemini API key for AI guidance; without one, the app serves template guidance

</details>

<details>
<summary><strong>Backend setup</strong></summary>

<br>

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env          # fill in the values, see "Environment variables"
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\python.exe -m uvicorn main:app --reload   # http://127.0.0.1:8000/health/db
```

Build the knowledge index once, from the repository root:

```powershell
backend\.venv\Scripts\python.exe scripts\build_knowledge_index.py
```

</details>

<details>
<summary><strong>Frontend setup</strong></summary>

<br>

```powershell
cd frontend
npm install
npm run dev          # http://localhost:5173, proxies /api to http://localhost:8000
npm run build        # production build in frontend/dist
```

</details>

<details>
<summary><strong>Environment variables</strong></summary>

<br>

All settings are documented in [backend/.env.example](backend/.env.example) and
[docs/configuration.md](docs/configuration.md). Never commit real values.

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | Supabase connection string (`postgresql+psycopg://…`) |
| `JWT_SECRET_KEY` | Token signing key, at least 32 random characters |
| `GROQ_API_KEY`, `GEMINI_API_KEY` | LLM providers (optional) |
| `OPENAQ_API_KEY` | Ground-station air-quality data (optional) |
| `APP_ENV`, `CORS_ORIGINS`, `REFRESH_COOKIE_PATH` | Production mode, exact frontend origin, refresh-cookie path |
| `ALERTS_CRON_SECRET`, `VAPID_*` | Hourly alerts job and web push keys |
| `VITE_API_BASE_URL` (frontend) | Backend URL for production builds |

</details>

<details>
<summary><strong>Running tests</strong></summary>

<br>

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -m unit          # no database needed
.\.venv\Scripts\python.exe -m pytest -m integration   # needs DATABASE_URL; rolled back
.\.venv\Scripts\python.exe -m pytest -m external      # calls live third-party APIs
cd ..
backend\.venv\Scripts\python.exe scripts\eval_retrieval.py   # Hit@1, Hit@3, MRR (offline)
```

Frontend: `npm run lint` and `npm run test:e2e` (first run: `npx playwright install chromium`).

</details>

<details>
<summary><strong>Deployment configuration</strong></summary>

<br>

| Service | Configuration |
|---|---|
| Render (backend) | Build `bash scripts/render_build.sh` · Start `cd backend && uvicorn main:app --host 0.0.0.0 --port $PORT` · Health check `/health/db` |
| Vercel (frontend) | Root directory `frontend` · Vite preset · `VITE_API_BASE_URL=<backend URL>` |
| GitHub Actions | [Hourly alerts workflow](.github/workflows/hourly-alerts.yml), with secrets `BACKEND_URL` and `ALERTS_CRON_SECRET` |

Run `alembic upgrade head` against the database whenever the schema changes.

</details>

## Current limitations

- **Not clinically validated:** risk scores are awareness estimates from environmental data and simplified thresholds.
- **Knowledge cards pending medical review.**
- **Some features are backend-only:** browser push notifications, the daily outlook and saved-memory management exist in the API but are not yet in the interface.
- **Session persistence:** the frontend and API run on different domains, so browsers that block third-party cookies (Safari, iOS browsers, Chrome Incognito) sign users out on reload. See [docs/frontend.md](docs/frontend.md) for the same-origin alternative.
- **Free-tier rate limits** can delay AI guidance; template guidance is served instead.

<details>
<summary><strong>Additional technical documentation</strong></summary>

<br>

| Topic | Documents |
|---|---|
| AI architecture | [AI design](docs/ai.md) · [Engineering policy](design.md) |
| Risk engine | [Risk engine](docs/risk-engine.md) · [Travel plan](docs/travel.md) · [Alerts](docs/alerts.md) |
| Environmental data | [Data sources](docs/environment-data.md) · [Caching](docs/caching.md) · [Free-tier limits](docs/free-tier.md) |
| Database and auth | [Database](docs/database.md) · [Data model](docs/data-model.md) · [Authentication](docs/auth.md) |
| API contracts | [Advice](docs/api-contract-advice.md) · [Phase 1](docs/api-contract-phase1.md) · [Phase 2](docs/api-contract-phase2.md) · [Phase 3](docs/api-contract-phase3.md) · [Phase 4](docs/api-contract-phase4.md) · [Trips & alerts](docs/api-contract-trips-alerts.md) |
| Deployment | [Configuration](docs/configuration.md) · [Frontend](docs/frontend.md) |

</details>

## Disclaimer

EcoHealth is an environmental health awareness platform, not a medical service. Its risk scores
are not clinically validated and must not be used for diagnosis or treatment. It never states
that an activity is medically safe. In an emergency, contact a doctor or local emergency services.
