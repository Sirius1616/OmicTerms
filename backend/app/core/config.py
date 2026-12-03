import warnings
from typing import Annotated, Any, Literal, Self
from urllib.parse import unquote, urlsplit

from pydantic import (
    AnyUrl,
    BeforeValidator,
    EmailStr,
    HttpUrl,
    PostgresDsn,
    computed_field,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict


def parse_cors(v: str) -> list[str] | str:
    if isinstance(v, str) and not v.startswith("[]"):
        return [i.strip() for i in v.split(",") if i.strip()]
    if isinstance(v, list | str):
        return v
    else:
        raise TypeError


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_ignore_empty=True, extra="ignore"
    )

    PROJECT_NAME: str = "OmicTerms"
    API_V1_STR: str = "/api/v1"
    UPLOAD_MAX_SIZE: int = 1024 * 1024 * 10
    UPLOAD_DIR: str = "uploads"
    EXTRACTION_JOB_MAX_ATTEMPTS: int = 3
    EXTRACTION_JOB_BACKOFF_SECONDS: list[int] = [1, 2]
    EXTRACTION_JOB_STALE_RUNNING_SECONDS: int = 300
    EXTRACTION_POLLER_ENABLED: bool = True
    EXTRACTION_POLL_INTERVAL: int = 15
    # Story 68 — reference sequence retrieval (UCSC getData/sequence). Only
    # this host is ever contacted; region size is hard-capped; responses are
    # cached content-addressed under the uploads directory.
    REFERENCE_BASE_URL: str = "https://api.genome.ucsc.edu"
    REFERENCE_TIMEOUT_SECONDS: float = 30.0
    REFERENCE_RATE_INTERVAL_SECONDS: float = 0.5
    REFERENCE_MAX_REGION_BP: int = 50_000
    REFERENCE_CACHE_DIR: str = "uploads/references"
    # Story 67-A — open annotation snapshots (ClinVar / gnomAD / VEP-lite).
    # Each source reads one cached, versioned TSV under
    # ANNOTATION_SNAPSHOT_DIR/<source>/; no live network annotation queries.
    ANNOTATION_SNAPSHOT_DIR: str = "data/annotations"
    VARIANT_EVIDENCE_MAX_VARIANTS: int = 500
    ENVIRONMENT: Literal["local", "development", "production"] = "local"
    BACKEND_CORS_ORIGIN: Annotated[list[AnyUrl] | str, BeforeValidator(parse_cors)] = []
    FRONTEND_HOST: str = "http://localhost:5173"
    SENTRY_DSN: HttpUrl | None = None
    SECRET_KEY: str
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE: int = 60 * 60 * 24 * 8
    RESET_TOKEN_EXPIRE: int = 60 * 15

    @computed_field
    @property
    def all_cors_origin(self) -> list[str]:
        return [str(origin).rstrip("/") for origin in self.BACKEND_CORS_ORIGIN] + [
            self.FRONTEND_HOST
        ]

    DATABASE_URL: str | None = None
    DATABASE_PORT: int = 5432
    DATABASE_HOST: str
    DATABASE_USERNAME: str
    DATABASE_PASSWORD: str
    DATABASE_NAME: str

    @model_validator(mode="before")
    @classmethod
    def _expand_database_url(cls, values: Any) -> Any:
        """Accept a Railway-style single ``DATABASE_URL`` connection string.

        Managed platforms (Railway, Heroku, Fly) hand out one URL instead of
        discrete fields. When ``DATABASE_URL`` is present it takes precedence
        and is decomposed into the discrete ``DATABASE_*`` fields this app
        already uses — existing deployments that set those fields directly
        (docker-compose, CI, local .env) are unaffected.
        """
        if not isinstance(values, dict):
            return values
        raw_url = values.get("DATABASE_URL")
        if not raw_url or not isinstance(raw_url, str):
            return values
        parsed = urlsplit(raw_url)
        scheme = parsed.scheme.split("+", 1)[0]
        if scheme not in ("postgres", "postgresql"):
            raise ValueError(
                f"DATABASE_URL must be a PostgreSQL connection string, "
                f"got scheme '{parsed.scheme}'"
            )
        values["DATABASE_USERNAME"] = unquote(parsed.username or "")
        values["DATABASE_PASSWORD"] = unquote(parsed.password or "")
        values["DATABASE_HOST"] = parsed.hostname or ""
        values["DATABASE_PORT"] = parsed.port or 5432
        values["DATABASE_NAME"] = parsed.path.lstrip("/") or ""
        return values

    @computed_field
    @property
    def DATABASE_URI(self) -> PostgresDsn:
        return PostgresDsn.build(
            scheme="postgresql+psycopg",
            host=self.DATABASE_HOST,
            username=self.DATABASE_USERNAME,
            password=self.DATABASE_PASSWORD,
            port=self.DATABASE_PORT,
            path=self.DATABASE_NAME,
        )

    SMTP_SSL: bool = True
    SMTP_TLS: bool = False
    SMTP_HOST: str | None = None
    SMTP_PORT: str | None = None
    SMTP_USER: str | None = None
    SMTP_PASSWORD: str | None = None
    EMAIL_FROM_EMAIL: EmailStr | None = None
    EMAIL_FROM_NAME: str | None = None

    @model_validator(mode="after")
    def _set_default_email(self) -> Self:
        if not self.EMAIL_FROM_NAME:
            self.EMAIL_FROM_NAME = self.PROJECT_NAME
        return self

    @computed_field
    @property
    def enable_email(self) -> bool:
        return bool(self.SMTP_HOST and self.EMAIL_FROM_EMAIL)

    EMAIL_TEST_USER: EmailStr = "test@example.com"
    FIRST_SUPERUSER: EmailStr
    FIRST_SUPERUSER_PASSWORD: str

    def _check_default_secret(self, var_name: str, value: str | None) -> None:
        if value == "change this":
            message = (
                f'The value of {var_name} is "change this"'
                "for security please change it, at least for deployment"
            )
            if self.ENVIRONMENT == "local":
                warnings.warn(message=message, stacklevel=1)
            else:
                raise TypeError(message)

    @model_validator(mode="after")
    def _enforce_non_default_secrets(self) -> Self:
        self._check_default_secret("SECRET_KEY", self.SECRET_KEY)
        self._check_default_secret("DATABASE_PASSWORD", self.DATABASE_PASSWORD)
        self._check_default_secret(
            "FIRST_SUPERUSER_PASSWORD", self.FIRST_SUPERUSER_PASSWORD
        )

        return self


settings = Settings()
