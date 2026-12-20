# Backend Configuration

EcoHealth's backend reads its configuration through `backend/app/core/config.py`,
which uses Pydantic Settings.

## Flow

```
OS environment variables ─┐ (highest priority)
backend/.env ─────────────┼─► Settings (validated, typed) ─► get_settings() (cached)
Class defaults ───────────┘ (lowest priority)
```

Application code should call `get_settings()` rather than create `Settings()`
directly. The settings are built once and then reused.

## Keys

| Key | Type | Default | Secret |
|---|---|---|---|
| `APP_NAME` | str | `EcoHealth API` | No |
| `APP_ENV` (alias `ENVIRONMENT`) | `development` / `test` / `production`; `production` forces the refresh cookie to `SameSite=None; Secure` | `development` | No |
| `DEBUG` | bool | `false` | No |
| `DATABASE_URL` | SecretStr (required) | none | **Yes** |

### AI foundation (go A1, see [ai.md](ai.md))

| Key | Type | Default | Secret |
|---|---|---|---|
| `AI_ENABLED` | bool | `true` (false = template advice only, no LLM calls) | No |
| `LLM_PROVIDER_ORDER` | comma list of `groq`, `gemini`, `ollama` | `groq,gemini,ollama` | No |
| `GROQ_API_KEY` / `GEMINI_API_KEY` | SecretStr (optional; provider skipped without it) | none | **Yes** |
| `GROQ_MODEL` | str (the Advisor and other roles not in `LLM_FAST_ROLES`) | `openai/gpt-oss-120b` | No |
| `GROQ_FAST_MODEL` / `LLM_FAST_ROLES` | str / comma list of agent roles | `openai/gpt-oss-20b` / `context_analyst,health_knowledge,safety_reviewer` | No |
| `GEMINI_MODEL` | str | `gemini-3.5-flash-lite` | No |
| `OLLAMA_BASE_URL` / `OLLAMA_MODEL` | str | `http://localhost:11434` / `llama3.2:3b` | No |
| `LLM_TIMEOUT_SECONDS` | float (0-120] | `20` | No |
| `LLM_MAX_OUTPUT_TOKENS` | int 64-8192 | `1024` | No |
| `LLM_TEMPERATURE` | float 0-1 (Safety reviewer always uses 0) | `0.2` | No |
| `LLM_MAX_RETRIES` | int 0-5 (timeouts/429/5xx only) | `2` | No |
| `AI_USER_DAILY_RUN_LIMIT` / `AI_GLOBAL_DAILY_RUN_LIMIT` | int (per UTC day) | `10` / `50` (fits Groq's free tier) | No |
| `LANGFUSE_ENABLED` | bool (tracing needs both keys too) | `true` | No |
| `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` | SecretStr (optional) | none | **Yes** |
| `LANGFUSE_BASE_URL` | str | `https://cloud.langfuse.com` | No |
| `LANGFUSE_CAPTURE_CONTENT` | bool (false = prompt/response text redacted) | `true` | No |

### Health knowledge base (go A2, see [ai.md](ai.md) section 11)

Relative paths are resolved against `backend/`. Both `.knowledge/` folders are gitignored.

| Key | Type | Default | Secret |
|---|---|---|---|
| `KNOWLEDGE_CARDS_DIR` | path | `knowledge/cards` | No |
| `KNOWLEDGE_INDEX_DIR` | path (ChromaDB folder) | `.knowledge/index` | No |
| `KNOWLEDGE_MODEL_CACHE_DIR` | path (model downloaded once, then reused) | `.knowledge/models` | No |
| `KNOWLEDGE_EMBEDDING_MODEL` | str (a fastembed model name) | `BAAI/bge-small-en-v1.5` | No |
| `KNOWLEDGE_MIN_SCORE` | float 0-1 (cosine similarity; lower results dropped) | `0.5` | No |
| `KNOWLEDGE_AUTO_REBUILD` | bool (rebuild on first use when cards/model changed) | `true` | No |
| `ALERTS_CRON_SECRET` | str (header X-Cron-Secret of `POST /internal/run-alerts`; unset = endpoint off) | none | **Yes** |
| `ALERTS_MAX_PER_USER_DAY` | int (hourly alerts per user per local day) | `6` | No |
| `ALERTS_AI_DAILY_LIMIT` | int (AI-written alert sentences, all users, per UTC day) | `20` | No |
| `ALERTS_BATCH_SIZE` | int (users per batch in the hourly job) | `20` | No |
| `VAPID_PUBLIC_KEY` | str (web push applicationServerKey; `scripts/generate_vapid_keys.py`) | none | No (public) |
| `VAPID_PRIVATE_KEY` | str (web push signing key) | none | **Yes** |
| `VAPID_SUBJECT` | str (`mailto:` or `https:` contact for push services) | `mailto:admin@example.com` | No |

Free-tier limits of every external service, and how our settings keep within them:
[free-tier.md](free-tier.md).

Blank keys count as "not set". Other settings (environment cache, auth) are listed in
`backend/.env.example` with comments.

Key names are case-insensitive. `DATABASE_URL` must start with
`postgresql+psycopg://` (the SQLAlchemy dialect for the Psycopg 3 driver) and
should point to the Supabase **Session Pooler** on port 5432.

## Deploying (Render backend + Vercel frontend)

- Build command (repo root): `bash scripts/render_build.sh` installs `backend/requirements.txt` and
  rebuilds the knowledge index and embedding model into `backend/.knowledge/` (`--force`). Render's
  free tier loses runtime disk writes on restart; files made by the build ship with the deploy.
- Start command: `cd backend && uvicorn main:app --host 0.0.0.0 --port $PORT` (Render sets `PORT`).
- Health check path: `/health/db` (no auth). Python: `.python-version` (3.12).
- Env vars: `APP_ENV=production`, `CORS_ORIGINS=<exact Vercel URL>`, `REFRESH_COOKIE_PATH=/auth`
  (the frontend calls the backend directly), plus `DATABASE_URL`, `JWT_SECRET_KEY` and the API keys.
- Frontend (Vercel): `VITE_API_BASE_URL=<Render URL>`; see [frontend.md](frontend.md) §2 and §11.

## Secret handling

- `backend/.env` is ignored by Git. Only `backend/.env.example` (placeholders) is committed.
- `DATABASE_URL` and every API key (`GROQ_API_KEY`, `GEMINI_API_KEY`, `LANGFUSE_*_KEY`, `OPENAQ_API_KEY`, `JWT_SECRET_KEY`) are `SecretStr`: `print(settings)` shows `**********`.
  Read the real value with `settings.database_url.get_secret_value()`, and only where a connection is created.
- `hide_input_in_errors=True` keeps raw values out of validation errors.
- `get_settings()` raises `ConfigurationError`, which lists only field names and reasons, never values.

## Local setup (PowerShell)

```powershell
Copy-Item backend\.env.example backend\.env
notepad backend\.env
```
