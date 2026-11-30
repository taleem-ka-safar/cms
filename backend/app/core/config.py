"""Application configuration.

All infrastructure settings and secrets come from environment variables (or a `.env`
file). Editable product settings (processing profiles, AI task options, pipeline toggles)
live in the database and are managed through the Settings API.
"""

from __future__ import annotations

import ipaddress
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}
MIN_SECRET_LENGTH = 16


def _split_csv(value: object) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v).strip()]
    return [part.strip() for part in str(value).split(",") if part.strip()]


def is_loopback_host(host: str) -> bool:
    host = host.strip().strip("[]")
    if host in {"localhost"}:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # ------------------------------------------------------------------ core
    env: Literal["development", "production", "test"] = Field(
        default="development", alias="STUDIO_ENV"
    )
    data_dir: Path = Field(default=Path("./data"), alias="DATA_DIR")
    database_url: str | None = Field(default=None, alias="DATABASE_URL")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")

    # --------------------------------------------------------------- storage
    storage_backend: Literal["local"] = Field(default="local", alias="STORAGE_BACKEND")
    storage_local_root: Path | None = Field(default=None, alias="STORAGE_LOCAL_ROOT")

    # ----------------------------------------------------- network/security
    backend_host: str = Field(default="127.0.0.1", alias="BACKEND_HOST")
    backend_port: int = Field(default=8000, alias="BACKEND_PORT")
    admin_access_secret: SecretStr | None = Field(default=None, alias="ADMIN_ACCESS_SECRET")
    session_secret: SecretStr | None = Field(default=None, alias="SESSION_SECRET")
    session_ttl_hours: int = Field(default=12, ge=1, le=24 * 30, alias="SESSION_TTL_HOURS")
    cookie_secure: Literal["auto", "true", "false"] = Field(default="auto", alias="COOKIE_SECURE")
    allowed_hosts_raw: str = Field(default="localhost,127.0.0.1,[::1]", alias="ALLOWED_HOSTS")
    allowed_origins_raw: str = Field(
        default="http://localhost:3000,http://127.0.0.1:3000", alias="ALLOWED_ORIGINS"
    )
    trusted_proxies_raw: str = Field(default="127.0.0.1,::1", alias="TRUSTED_PROXIES")
    allow_network_access: bool = Field(default=False, alias="ALLOW_NETWORK_ACCESS")
    login_max_attempts: int = Field(default=5, alias="LOGIN_MAX_ATTEMPTS")
    login_window_seconds: int = Field(default=300, alias="LOGIN_WINDOW_SECONDS")

    # ---------------------------------------------------------------- uploads
    max_upload_size_mb: int = Field(default=500, ge=1, le=10_240, alias="MAX_UPLOAD_SIZE_MB")
    upload_chunk_size_mb: int = Field(default=8, ge=1, le=15, alias="UPLOAD_CHUNK_SIZE_MB")
    upload_session_ttl_hours: int = Field(default=24, alias="UPLOAD_SESSION_TTL_HOURS")

    # ----------------------------------------------------------------- worker
    worker_concurrency: int = Field(default=2, ge=1, le=32, alias="WORKER_CONCURRENCY")
    job_lease_seconds: int = Field(default=120, ge=15, alias="JOB_LEASE_SECONDS")
    job_max_attempts: int = Field(default=3, ge=1, le=10, alias="JOB_MAX_ATTEMPTS")
    worker_poll_interval: float = Field(default=1.0, alias="WORKER_POLL_INTERVAL")

    # -------------------------------------------------------------------- OCR
    ocr_engine: Literal["tesseract"] = Field(default="tesseract", alias="OCR_ENGINE")
    tesseract_cmd: str = Field(default="tesseract", alias="TESSERACT_CMD")
    ocr_languages: str = Field(default="eng", alias="OCR_LANGUAGES")
    ocr_timeout_seconds: int = Field(default=180, alias="OCR_TIMEOUT_SECONDS")
    libreoffice_cmd: str | None = Field(default=None, alias="LIBREOFFICE_CMD")

    # --------------------------------------------------------------------- AI
    ai_provider: Literal["none", "openai", "openai_compatible", "anthropic", "gemini"] = Field(
        default="none", alias="AI_PROVIDER"
    )
    ai_model: str | None = Field(default=None, alias="AI_MODEL")
    ai_api_key: SecretStr | None = Field(default=None, alias="AI_API_KEY")
    ai_base_url: str | None = Field(default=None, alias="AI_BASE_URL")
    ai_temperature: float = Field(default=0.3, ge=0, le=2, alias="AI_TEMPERATURE")
    ai_max_output_tokens: int = Field(default=4096, ge=256, le=64_000, alias="AI_MAX_OUTPUT_TOKENS")
    ai_timeout_seconds: float = Field(default=120, alias="AI_TIMEOUT_SECONDS")
    ai_max_retries: int = Field(default=4, ge=0, le=10, alias="AI_MAX_RETRIES")
    ai_requests_per_minute: int = Field(default=30, ge=1, alias="AI_REQUESTS_PER_MINUTE")
    ai_structured_output: Literal["auto", "json_schema", "json_object", "prompt"] = Field(
        default="auto", alias="AI_STRUCTURED_OUTPUT"
    )
    ai_price_input_per_mtok: float | None = Field(default=None, alias="AI_PRICE_INPUT_PER_MTOK")
    ai_price_output_per_mtok: float | None = Field(default=None, alias="AI_PRICE_OUTPUT_PER_MTOK")
    openai_api_key: SecretStr | None = Field(default=None, alias="OPENAI_API_KEY")
    anthropic_api_key: SecretStr | None = Field(default=None, alias="ANTHROPIC_API_KEY")
    gemini_api_key: SecretStr | None = Field(default=None, alias="GEMINI_API_KEY")

    # ------------------------------------------------------------- validators
    @field_validator("database_url", "ai_base_url", "ai_model", "libreoffice_cmd", mode="before")
    @classmethod
    def _empty_to_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator(
        "admin_access_secret",
        "session_secret",
        "ai_api_key",
        "openai_api_key",
        "anthropic_api_key",
        "gemini_api_key",
        mode="before",
    )
    @classmethod
    def _empty_secret_to_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @model_validator(mode="after")
    def _derive_paths(self) -> Settings:
        self.data_dir = self.data_dir.expanduser().resolve()
        if self.storage_local_root is None:
            self.storage_local_root = self.data_dir / "storage"
        else:
            self.storage_local_root = self.storage_local_root.expanduser().resolve()
        if self.database_url is None:
            db_path = self.data_dir / "db" / "studio.db"
            self.database_url = f"sqlite:///{db_path}"
        return self

    # ------------------------------------------------------------- properties
    @property
    def allowed_hosts(self) -> list[str]:
        return _split_csv(self.allowed_hosts_raw)

    @property
    def allowed_origins(self) -> list[str]:
        return [o.rstrip("/") for o in _split_csv(self.allowed_origins_raw)]

    @property
    def trusted_proxies(self) -> list[str]:
        return _split_csv(self.trusted_proxies_raw)

    @property
    def is_sqlite(self) -> bool:
        return (self.database_url or "").startswith("sqlite")

    @property
    def sqlite_path(self) -> Path | None:
        url = self.database_url or ""
        if not url.startswith("sqlite:///"):
            return None
        raw = url.removeprefix("sqlite:///")
        if raw in {"", ":memory:"}:
            return None
        return Path(raw)

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_size_mb * 1024 * 1024

    @property
    def upload_chunk_bytes(self) -> int:
        return self.upload_chunk_size_mb * 1024 * 1024

    @property
    def tmp_dir(self) -> Path:
        return self.data_dir / "tmp"

    @property
    def ocr_language_list(self) -> list[str]:
        return [lang for lang in self.ocr_languages.replace(",", "+").split("+") if lang]

    @property
    def resolved_ai_api_key(self) -> str | None:
        """API key for the configured provider. Never send this to the frontend."""
        if self.ai_api_key is not None:
            return self.ai_api_key.get_secret_value()
        provider_keys = {
            "openai": self.openai_api_key,
            "anthropic": self.anthropic_api_key,
            "gemini": self.gemini_api_key,
        }
        key = provider_keys.get(self.ai_provider)
        return key.get_secret_value() if key is not None else None

    @property
    def binds_to_network(self) -> bool:
        return not is_loopback_host(self.backend_host)

    def security_problems(self) -> list[str]:
        """Return configuration problems that must block startup."""
        problems: list[str] = []
        secret = self.admin_access_secret.get_secret_value() if self.admin_access_secret else ""
        if not secret:
            problems.append(
                "ADMIN_ACCESS_SECRET is not set. Generate one with "
                "`python -m app.cli generate-secret` and add it to .env."
            )
        elif len(secret) < MIN_SECRET_LENGTH:
            problems.append(
                f"ADMIN_ACCESS_SECRET must be at least {MIN_SECRET_LENGTH} characters long."
            )
        if self.binds_to_network and not self.allow_network_access:
            problems.append(
                f"BACKEND_HOST={self.backend_host} exposes the API beyond this machine. "
                "Set ALLOW_NETWORK_ACCESS=true to confirm (see SECURITY.md)."
            )
        return problems


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def reset_settings_cache() -> None:
    get_settings.cache_clear()
