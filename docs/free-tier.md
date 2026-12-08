# Free-tier limits and safeguards

EcoHealth must run entirely on free tiers. This page lists every external service the
project uses or plans to use, the free-tier limits, what we use it for, the safeguards
already in our code, and the risks.

**How the limits were checked:** each provider's official pricing, docs or terms page
was opened in a browser on **2026-12-07** (go A2). A limit that could not be read on an
official page says **unverified**. Providers change free tiers often, so check the
linked page again before a demo or a deployment.

## Summary table

| Service | Free-tier limits (official page) | What EcoHealth uses it for | Safeguards in our code | Risks |
|---|---|---|---|---|
| **Supabase** (PostgreSQL) | Free plan: 500 MB database per project, 5 GB egress + 5 GB cached egress, 1 GB file storage, 50,000 monthly active users, shared CPU / 500 MB RAM, max 2 active projects, unlimited API requests. **Projects are paused after 1 week of inactivity.** No backups on Free. ([pricing](https://supabase.com/pricing)) | All app data: users, family members, routines, trips, alerts, `env_cache`, `ai_usage_daily`, refresh tokens | Provider results cached per grid cell in `env_cache` (fewer writes per user); integration tests roll back; A2 adds **no** tables or queries | Pausing after 7 idle days breaks a demo (see below). No backups: export important demo data. 500 MB is ample for the prototype |
| **Open-Meteo** (forecast, air quality, elevation, geocoding, historical archive) | Free API, **non-commercial use only**: fewer than 10,000 calls/day, 5,000/hour, 600/minute; data under CC-BY 4.0 (attribution). Limits apply per IP address; the terms warn that apps on shared hosts such as **Vercel or Render may be rate-limited earlier**. ([terms](https://open-meteo.com/en/terms)) | Weather and air-quality forecasts, elevation, place search, past-years climate for trip estimates | `env_cache`: 30-min TTL for forecast and air quality, 30 days for elevation and climate, shared per 0.05° cell; stale fallback up to 6 h; one bounded retry | Shared outbound IP on Render can hit limits early. Commercial use would need a paid plan. Attribution must be shown in the frontend |
| **OpenAQ v3** | Free key: 60 requests/minute, 2,000 requests/hour, per API key. Repeated overuse can lead to a temporary or permanent ban; attribution required. ([rate limits](https://docs.openaq.org/using-the-api/rate-limits)) | Ground-station PM readings (optional; skipped without `OPENAQ_API_KEY`) | Optional provider; 30-min TTL in `env_cache`; readings older than `OPENAQ_MAX_AGE_HOURS` ignored | Low at prototype scale. A 429 marks the provider failed for that request; the rest still works |
| **OpenStreetMap Overpass** (`overpass-api.de`) | The main instance's usage policy (OSM wiki) says it is for the OSM community; use in websites and apps that only display OSM data is **strongly discouraged**, commercial use is against the policy, and response times can be long. Quantitative quotas: **unverified** on the page read. ([Overpass API wiki](https://wiki.openstreetmap.org/wiki/Overpass_API)) | Travel Mode: hospitals near trip stops | 30-day TTL per grid cell (`ENV_CACHE_TTL_HOSPITALS_DAYS`), so each area is asked at most once a month; time budget per call | **Policy risk:** our use may not be welcome on the main instance. Before public use: switch to another public instance with a fitting policy, self-host, or use a downloaded extract |
| **Groq** (LLM, first provider) | Free plan, `openai/gpt-oss-120b`: 30 requests/min, 1,000 requests/day, **8,000 tokens/min**, 200,000 tokens/day (same for `openai/gpt-oss-20b`). Limits are per organisation; cached tokens do not count. ([rate limits](https://console.groq.com/docs/rate-limits)) | Agent LLM calls (A3) | `ResilientChatModel`: retries 429 with backoff, then the next provider; `AI_USER_DAILY_RUN_LIMIT` (10) and `AI_GLOBAL_DAILY_RUN_LIMIT` (500); template advice on any failure | **Tokens per minute** limit one 4-agent run (see below). 200,000 tokens/day allows only about 25-40 runs per day, far below the global limit of 500 |
| **Google Gemini API** (second provider) | Free-tier numbers are shown only per project in AI Studio, not on the docs page: **unverified**. Terms for unpaid services: Google **uses submitted content and responses to improve its products and models**, and **human reviewers may read** inputs and outputs; do not submit sensitive, confidential or personal information. ([rate limits](https://ai.google.dev/gemini-api/docs/rate-limits), [terms](https://ai.google.dev/gemini-api/terms)) | Fallback LLM when Groq fails | Receives only the pseudonymised context (`context.py`, no names, ids or coordinates); can be removed with `LLM_PROVIDER_ORDER=groq,ollama` | Health-related (even pseudonymised) context on an unpaid tier: **use test or synthetic data only** with Gemini; turn it off for any user study |
| **Ollama** (local LLM, last fallback) | No service limits: runs on your own machine. Needs local RAM/CPU for the model. ([library](https://ollama.com/library/llama3.2)) | Last LLM fallback in development | Skipped automatically when `GET /api/tags` does not answer in 1.5 s | Not available on Render's free service (512 MB RAM); local development only |
| **Langfuse Cloud** (tracing) | Hobby (free): 50,000 units/month, 30 days of data access, 2 users, ingestion 1,000 requests/min. ([pricing](https://langfuse.com/pricing)) | Optional LLM tracing (A1/A3) | Off without both keys; tracing errors never break advice; `LANGFUSE_CAPTURE_CONTENT=false` redacts text | Units can run out during heavy testing (tracing then stops, the app keeps working). Traces older than 30 days are not visible |
| **Vercel** (frontend) | Hobby: 1M CDN requests/month and 100 GB Fast Data Transfer/month ([pricing](https://vercel.com/pricing)); build time 45 min per deployment, 100 deployments/day, functions max 300 s and 2 GB / 1 vCPU, runtime logs kept 1 hour ([limits](https://vercel.com/docs/limits)). Hobby commercial-use rule: **unverified** (not on the pages read) | Next.js frontend and the `/api` proxy to the backend | Static pages, API calls proxied to Render | Low at prototype scale |
| **Render** (backend) | Free web service: **512 MB RAM, 0.1 CPU**; **spins down after 15 minutes without inbound traffic** and takes **about one minute** to spin up; 750 free instance hours per workspace per month; **ephemeral filesystem** (changes lost on redeploy, restart or spin-down; no persistent disk on free services); may be restarted at any time ([free docs](https://render.com/docs/free)). Hobby workspace: 5 GB outbound bandwidth/month, 500 build minutes/month ([pricing](https://render.com/pricing)) | FastAPI backend, risk engine, AI flow, knowledge index | Knowledge index and model on local disk, built at deploy time (see below); no in-memory state needed across restarts | **RAM** (512 MB) for FastAPI + LangChain + ChromaDB + the ONNX model must be measured (docs/ai.md section 11). Cold starts after 15 idle minutes. Files written at runtime are lost |
| **Local embedding model** (BAAI/bge-small-en-v1.5, ONNX, via fastembed) | Free and local: quantised ONNX file `model_optimized.onnx` is **66.5 MB**, repository 67.4 MB, licence MIT ([model files](https://huggingface.co/Qdrant/bge-small-en-v1.5-onnx-Q/tree/main)). Download from Hugging Face once | Embeddings for the health knowledge index and queries (A2) | Downloaded once into `KNOWLEDGE_MODEL_CACHE_DIR` and loaded with `local_files_only` afterwards; Hugging Face telemetry off; 1 ONNX thread | On Render the cache folder is ephemeral: download it during the **build**, not at runtime (see below) |
| **ChromaDB** (vector store, library) | Open-source library on local disk; no service, no limits | Vector index of the knowledge cards | Telemetry switched off (`anonymized_telemetry=False`) | Index size is tiny (53 cards); RAM must be measured |
| **OpenFreeMap / MapLibre** (map tiles, planned frontend) | OpenFreeMap public instance: free, **no limits on map views or requests**, no registration, API keys or cookies; funded by donations ([openfreemap.org](https://openfreemap.org/)). MapLibre GL JS is an open-source library (no service). Map data from OpenStreetMap (attribution required) | Maps in the frontend (later) | None needed | No SLA: the public instance could change or slow down. Attribution must be shown |

## Free-tier behaviours that affect the demo

- **Supabase pauses inactive projects.** A Free project is paused after one week of
  inactivity. Log in or run any request (for example `GET /health/db`) at least every few
  days before a demo; un-pausing from the dashboard takes a few minutes.
- **Render's free service sleeps.** After 15 minutes without requests it spins down;
  the next request waits about a minute while it starts again. Open the backend URL a
  minute before a demo. Runtime files (including anything downloaded at runtime) are
  lost when it sleeps.
- **Groq tokens per minute for a 4-agent run.** One advice run calls four agents
  (Context analyst with tools, Health knowledge, Advisor, Safety reviewer), up to two
  revision loops, each call carrying its system rules, the pseudonymised context and
  retrieved passages. A run can easily use 6,000-10,000 tokens, which is close to or
  above Groq's 8,000 tokens per minute, so two runs in the same minute will hit HTTP
  429. The fallback then moves to Gemini (if configured) or template advice. A3 must
  keep prompts compact, measure tokens per run, and should lower
  `AI_GLOBAL_DAILY_RUN_LIMIT` to fit 200,000 tokens per day (about 25-40 runs).
- **Open-Meteo per-IP limits on shared hosts.** Render's outbound IPs are shared with
  other apps; Open-Meteo states such apps may be rate-limited earlier. The 30-minute
  grid cache keeps our own call count low.

## Knowledge index on Render (no re-download on every start)

Render's free filesystem is ephemeral, so a model downloaded at runtime would be
downloaded again after every spin-down. Instead, build the index during the deploy:

```text
Build command:  pip install -r requirements.txt && python ../scripts/build_knowledge_index.py
```

The build step downloads the model into `KNOWLEDGE_MODEL_CACHE_DIR` and writes the index
into `KNOWLEDGE_INDEX_DIR`; both are part of the deployed files and are only read at
runtime. (To confirm at the first deployment: that files created by the build command
are present at runtime on the free plan.) If the index is missing at runtime,
`KnowledgeIndexMissing` makes the advice flow use template advice instead of failing.

## Limits we could not verify

- Gemini API free-tier request and token numbers (shown only inside AI Studio).
- Overpass main instance: request or data quotas (only the usage policy text was read).
- Vercel Hobby: the commercial-use restriction (not on the pages read).
- Peak RAM of the backend with the knowledge index on Render: not measured yet (see
  docs/ai.md section 11).
