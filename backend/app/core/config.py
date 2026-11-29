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

from pydantic import Field, SecretStr, ValidationError, field_validator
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
    )

    app_name: str = "EcoHealth API"
    app_env: Literal["development", "test", "production"] = "development"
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
    refresh_cookie_secure: bool = False  # MUST be true in production (HTTPS)
    refresh_cookie_samesite: Literal["lax", "strict", "none"] = "lax"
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

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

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
