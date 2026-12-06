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
| `APP_ENV` | `development` / `test` / `production` | `development` | No |
| `DEBUG` | bool | `false` | No |
| `DATABASE_URL` | SecretStr (required) | none | **Yes** |

### AI foundation (go A1, see [ai.md](ai.md))

| Key | Type | Default | Secret |
|---|---|---|---|
| `AI_ENABLED` | bool | `true` (false = template advice only, no LLM calls) | No |
| `LLM_PROVIDER_ORDER` | comma list of `groq`, `gemini`, `ollama` | `groq,gemini,ollama` | No |
| `GROQ_API_KEY` / `GEMINI_API_KEY` | SecretStr (optional; provider skipped without it) | none | **Yes** |
| `GROQ_MODEL` | str | `openai/gpt-oss-120b` | No |
| `GEMINI_MODEL` | str | `gemini-3.5-flash-lite` | No |
| `OLLAMA_BASE_URL` / `OLLAMA_MODEL` | str | `http://localhost:11434` / `llama3.2:3b` | No |
| `LLM_TIMEOUT_SECONDS` | float (0-120] | `20` | No |
| `LLM_MAX_OUTPUT_TOKENS` | int 64-8192 | `1024` | No |
| `LLM_TEMPERATURE` | float 0-1 (Safety reviewer always uses 0) | `0.2` | No |
| `LLM_MAX_RETRIES` | int 0-5 (timeouts/429/5xx only) | `2` | No |
| `AI_USER_DAILY_RUN_LIMIT` / `AI_GLOBAL_DAILY_RUN_LIMIT` | int (per UTC day) | `10` / `500` | No |
| `LANGFUSE_ENABLED` | bool (tracing needs both keys too) | `true` | No |
| `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` | SecretStr (optional) | none | **Yes** |
| `LANGFUSE_BASE_URL` | str | `https://cloud.langfuse.com` | No |
| `LANGFUSE_CAPTURE_CONTENT` | bool (false = prompt/response text redacted) | `true` | No |

Blank keys count as "not set". Other settings (environment cache, auth) are listed in
`backend/.env.example` with comments.

Key names are case-insensitive. `DATABASE_URL` must start with
`postgresql+psycopg://` (the SQLAlchemy dialect for the Psycopg 3 driver) and
should point to the Supabase **Session Pooler** on port 5432.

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
