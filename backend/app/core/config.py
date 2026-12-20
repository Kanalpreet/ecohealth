"""Application configuration for the EcoHealth backend.

Values are loaded (in priority order) from:
  1. Real OS environment variables
  2. backend/.env
  3. Defaults declared on the Settings class

Secrets such as DATABASE_URL are stored as SecretStr so they never appear
in print(), logs or validation error messages.
"""

from functools import lru_cache
from ipaddress import IPv4Network, IPv6Network, ip_network
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, SecretStr, ValidationError, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/app/core/config.py -> parents[2] is backend/
BACKEND_DIR = Path(__file__).resolve().parents[2]
ENV_FILE = BACKEND_DIR / ".env"

REQUIRED_DB_SCHEME = "postgresql+psycopg://"

IPNetwork = IPv4Network | IPv6Network
_LOCALHOST_NETWORKS = ("127.0.0.1/32", "::1/128")


def parse_trusted_proxies(value: str) -> tuple[IPNetwork, ...]:
    """'localhost, 10.0.0.0/8' -> networks. 'localhost' means 127.0.0.1 and ::1. Empty = trust none."""
    networks: list[IPNetwork] = []
    for raw in value.split(","):
        entry = raw.strip()
        if not entry:
            continue
        if entry.lower() == "localhost":
            networks.extend(ip_network(n) for n in _LOCALHOST_NETWORKS)
            continue
        try:
            networks.append(ip_network(entry, strict=False))
        except ValueError:
            raise ValueError("TRUSTED_PROXIES must be comma-separated IP addresses, CIDR ranges or 'localhost'") from None
    return tuple(networks)


class ConfigurationError(RuntimeError):
    """Raised when settings are missing or invalid. Never contains secret values."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        case_sensitive=False,  # APP_ENV in .env maps to the app_env attribute
        extra="ignore",  # unknown keys in .env (for future milestones) are ignored
        hide_input_in_errors=True,  # never echo raw values (e.g. passwords) in errors
        populate_by_name=True,  # Settings(app_env=...) still works next to the env-var aliases
    )

    app_name: str = "EcoHealth API"
    # Deploy mode, from APP_ENV (or ENVIRONMENT, same meaning; APP_ENV wins if both are set).
    # production also forces the refresh cookie to SameSite=None; Secure (see cookie_secure).
    app_env: Literal["development", "test", "production"] = Field(
        default="development", validation_alias=AliasChoices("app_env", "environment"))
    debug: bool = False
    database_url: SecretStr  # required: no default

    # ---- Environmental data (Go 2) ----
    # Optional: without a key the OpenAQ station data is skipped, everything else works.
    openaq_api_key: SecretStr | None = None
    # Station readings older than this are ignored / marked stale.
    openaq_max_age_hours: float = Field(default=3.0, gt=0, le=72)

    # ---- Environmental data cache (Go 3), see docs/caching.md ----
    env_cache_grid_degrees: float = Field(default=0.05, ge=0.001, le=1.0)
    # Finer grid for elevation only (~1 km): elevation changes fast in mountains.
    env_cache_elevation_grid_degrees: float = Field(default=0.01, ge=0.001, le=1.0)
    env_cache_ttl_weather_minutes: int = Field(default=30, ge=1, le=24 * 60)
    env_cache_ttl_air_quality_minutes: int = Field(default=30, ge=1, le=24 * 60)
    env_cache_ttl_openaq_minutes: int = Field(default=30, ge=1, le=24 * 60)
    env_cache_ttl_elevation_days: int = Field(default=30, ge=1, le=365)
    # Travel Mode: seasonal estimate (past years' daily means) and hospitals (OpenStreetMap).
    env_cache_ttl_climate_days: int = Field(default=30, ge=1, le=365)
    env_cache_ttl_hospitals_days: int = Field(default=30, ge=1, le=365)
    env_cache_max_stale_hours: float = Field(default=6.0, gt=0, le=72)

    # ---- Authentication (Go 5), see docs/auth.md ----
    # Required for auth endpoints; optional here so tools/tests without auth still load settings.
    jwt_secret_key: SecretStr | None = None
    access_token_expire_minutes: int = Field(default=30, ge=1, le=24 * 60)
    refresh_token_expire_days: int = Field(default=7, ge=1, le=90)
    # APP_ENV/ENVIRONMENT=production forces the refresh cookie to SameSite=None; Secure (HTTPS,
    # frontend and API on different domains) whatever the two settings below say; in
    # development/test they are used as they are (localhost: Lax, not Secure).
    refresh_cookie_secure: bool = False  # development only; production is always Secure
    refresh_cookie_samesite: Literal["lax", "strict", "none"] = "lax"  # development only
    # The path the BROWSER uses for the auth endpoints. The frontend calls the API through a
    # same-origin /api proxy (Vite dev server / Vercel rewrite) that strips the prefix, so the
    # browser sees /api/auth/... even though FastAPI serves /auth/... (docs/frontend.md).
    refresh_cookie_path: str = "/api/auth"
    cors_origins: str = "http://localhost:3000"  # comma-separated
    login_max_failures_per_email: int = Field(default=5, ge=1, le=100)
    login_max_attempts_per_ip: int = Field(default=20, ge=1, le=1000)
    login_window_minutes: int = Field(default=15, ge=1, le=24 * 60)
    # Comma-separated IPs/CIDR ranges of reverse proxies whose X-Forwarded-For header is
    # believed (per-IP login limit). "localhost" = 127.0.0.1 and ::1 (the Vite dev proxy).
    trusted_proxies: str = "localhost"

    # ---- AI foundation (go A1), see docs/ai.md ----
    # false = every advice request gets the deterministic template advice (no LLM call at all).
    ai_enabled: bool = True
    # Comma-separated, tried in this order. A provider without a key (or an unreachable
    # Ollama) is skipped automatically.
    llm_provider_order: str = "groq,gemini,ollama"
    groq_model: str = "openai/gpt-oss-120b"
    # Smaller/faster Groq model for the roles listed in LLM_FAST_ROLES (go A3).
    groq_fast_model: str = "openai/gpt-oss-20b"
    llm_fast_roles: str = "context_analyst,health_knowledge,safety_reviewer"
    gemini_model: str = "gemini-3.5-flash-lite"
    ollama_model: str = "llama3.2:3b"
    groq_api_key: SecretStr | None = None
    gemini_api_key: SecretStr | None = None
    ollama_base_url: str = "http://localhost:11434"
    llm_timeout_seconds: float = Field(default=20.0, gt=0, le=120)
    llm_max_output_tokens: int = Field(default=1024, ge=64, le=8192)
    llm_temperature: float = Field(default=0.2, ge=0.0, le=1.0)
    # Retries per provider for timeouts / HTTP 429 / 5xx only (never for auth or other 4xx).
    llm_max_retries: int = Field(default=2, ge=0, le=5)
    # Usage limits: one "run" = one advice generation (all agent calls inside it). Over the
    # limit -> template advice, not an error. Days are UTC calendar days.
    ai_user_daily_run_limit: int = Field(default=10, ge=0, le=1000)
    # Global default sized for Groq's free tier (one run is ~4-8 LLM calls, a few thousand tokens).
    ai_global_daily_run_limit: int = Field(default=50, ge=0, le=100_000)
    # Langfuse cloud tracing: on only when both keys are set and this is true.
    langfuse_enabled: bool = True
    langfuse_public_key: SecretStr | None = None
    langfuse_secret_key: SecretStr | None = None
    langfuse_base_url: str = "https://cloud.langfuse.com"
    # false = traces keep only timings, models, tokens and tags; prompt/response text is redacted.
    langfuse_capture_content: bool = True

    # ---- Chat assistant (Phase 3), see docs/api-contract-phase3.md ----
    chat_daily_message_limit: int = Field(default=20, ge=0, le=1000)  # per user per UTC day; over -> 429
    # Tavily web search (optional; without a key the web_search tool is simply not offered).
    tavily_api_key: SecretStr | None = None
    web_search_daily_limit: int = Field(default=10, ge=0, le=100)  # per user per UTC day
    web_search_cache_minutes: int = Field(default=60, ge=1, le=24 * 60)

    # ---- Phase 4: hourly alerts and web push, see docs/api-contract-phase4.md ----
    # Shared secret for POST /internal/run-alerts (header X-Cron-Secret). Unset -> the endpoint is off (503).
    alerts_cron_secret: SecretStr | None = None
    alerts_max_per_user_day: int = Field(default=6, ge=0, le=50)
    alerts_ai_daily_limit: int = Field(default=20, ge=0, le=200)  # AI-written sentences, all users, per UTC day
    alerts_batch_size: int = Field(default=20, ge=1, le=200)  # users loaded per batch
    # VAPID keys for browser web push (scripts/generate_vapid_keys.py). Unset -> no pushes are sent.
    vapid_public_key: str | None = None
    vapid_private_key: SecretStr | None = None
    vapid_subject: str = "mailto:admin@example.com"

    @field_validator("alerts_cron_secret", "vapid_private_key", mode="before")
    @classmethod
    def blank_secret_means_unset(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("vapid_public_key", mode="before")
    @classmethod
    def blank_public_key_means_unset(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    # ---- Health knowledge base / RAG (go A2), see docs/ai.md section 11 ----
    # Relative paths are resolved against backend/. Both folders are gitignored.
    knowledge_cards_dir: Path = Path("knowledge/cards")
    knowledge_index_dir: Path = Path(".knowledge/index")  # ChromaDB persistent folder
    knowledge_model_cache_dir: Path = Path(".knowledge/models")  # embedding model, downloaded once
    knowledge_embedding_model: str = "BAAI/bge-small-en-v1.5"  # fastembed (ONNX, quantised)
    # Results below this cosine similarity are dropped (an empty list beats a weak match).
    knowledge_min_score: float = Field(default=0.5, ge=0.0, le=1.0)
    # Rebuild the index on first use when the cards, model or chunk settings changed.
    knowledge_auto_rebuild: bool = True

    @field_validator("knowledge_cards_dir", "knowledge_index_dir", "knowledge_model_cache_dir")
    @classmethod
    def knowledge_path_from_backend(cls, value: Path) -> Path:
        return value if value.is_absolute() else (BACKEND_DIR / value).resolve()

    @property
    def fast_roles(self) -> set[str]:
        return {r.strip() for r in self.llm_fast_roles.split(",") if r.strip()}

    @property
    def llm_providers(self) -> list[str]:
        return [p.strip().lower() for p in self.llm_provider_order.split(",") if p.strip()]

    @field_validator("llm_provider_order")
    @classmethod
    def provider_order_is_valid(cls, value: str) -> str:
        names = [p.strip().lower() for p in value.split(",") if p.strip()]
        unknown = sorted(set(names) - {"groq", "gemini", "ollama"})
        if unknown:
            raise ValueError(f"LLM_PROVIDER_ORDER has unknown provider(s): {', '.join(unknown)}")
        if len(names) != len(set(names)):
            raise ValueError("LLM_PROVIDER_ORDER lists a provider twice")
        return value

    @field_validator(
        "groq_api_key", "gemini_api_key", "langfuse_public_key", "langfuse_secret_key", mode="before"
    )
    @classmethod
    def blank_ai_key_means_unset(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip().rstrip("/") for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def cookie_secure(self) -> bool:
        """Secure flag of the refresh cookie (always on in production)."""
        return True if self.is_production else self.refresh_cookie_secure

    @property
    def cookie_samesite(self) -> Literal["lax", "strict", "none"]:
        """SameSite of the refresh cookie: None in production (cross-site frontend), else the setting."""
        return "none" if self.is_production else self.refresh_cookie_samesite

    @field_validator("app_env", mode="before")
    @classmethod
    def environment_lowercase(cls, value: object) -> object:
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("cors_origins")
    @classmethod
    def cors_origins_are_exact(cls, value: str) -> str:
        # The API allows credentials (the refresh cookie): browsers refuse "*" with credentials,
        # so every origin must be listed exactly (scheme + host [+ port], no path).
        for origin in (o.strip() for o in value.split(",") if o.strip()):
            if "*" in origin:
                raise ValueError("CORS_ORIGINS must list exact origins (e.g. https://ecohealth.vercel.app), no '*'")
            if not origin.startswith(("http://", "https://")):
                raise ValueError(f"CORS_ORIGINS entry {origin!r} must start with http:// or https://")
        return value

    @property
    def trusted_proxy_networks(self) -> tuple[IPNetwork, ...]:
        return parse_trusted_proxies(self.trusted_proxies)

    @field_validator("refresh_cookie_path")
    @classmethod
    def cookie_path_is_safe(cls, value: str) -> str:
        value = value.strip()
        if not value.startswith("/") or any(c in value for c in ';,"\\') or any(c.isspace() for c in value):
            raise ValueError("REFRESH_COOKIE_PATH must be a URL path starting with '/', e.g. /api/auth")
        return value.rstrip("/") or "/"

    @field_validator("trusted_proxies")
    @classmethod
    def trusted_proxies_are_valid(cls, value: str) -> str:
        parse_trusted_proxies(value)  # raises ValueError on a bad entry
        return value

    @field_validator("jwt_secret_key", mode="before")
    @classmethod
    def jwt_secret_long_enough(cls, value: object) -> object:
        if isinstance(value, str):
            if not value.strip():
                return None
            if len(value.strip()) < 32:
                raise ValueError("JWT_SECRET_KEY must be at least 32 characters")
        return value

    @field_validator("openaq_api_key", mode="before")
    @classmethod
    def blank_key_means_unset(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("database_url")
    @classmethod
    def check_driver_scheme(cls, value: SecretStr) -> SecretStr:
        """Require the SQLAlchemy + Psycopg 3 URL scheme. Does NOT connect."""
        if not value.get_secret_value().startswith(REQUIRED_DB_SCHEME):
            raise ValueError(
                f"DATABASE_URL must start with '{REQUIRED_DB_SCHEME}' "
                "(Supabase shows 'postgresql://'; add '+psycopg')."
            )
        return value


def _describe_errors(error: ValidationError) -> str:
    """Build a readable summary using only field names and messages (no values)."""
    lines = []
    for item in error.errors(include_input=False, include_url=False):
        field = ".".join(str(part) for part in item["loc"]).upper() or "SETTINGS"
        lines.append(f"  - {field}: {item['msg']}")
    return "\n".join(lines)


@lru_cache
def get_settings() -> Settings:
    """Return the application settings, created once and then reused."""
    try:
        return Settings()
    except ValidationError as error:
        raise ConfigurationError(
            "Invalid or missing EcoHealth configuration:\n"
            f"{_describe_errors(error)}\n"
            "Copy backend/.env.example to backend/.env and fill in the values."
        ) from None  # 'from None' hides the original error, which may hold details
