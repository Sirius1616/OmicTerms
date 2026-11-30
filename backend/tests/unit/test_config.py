"""DATABASE_URL parsing (Railway-style single connection string)."""

import pytest
from pydantic import ValidationError

from app.core.config import Settings

_BASE_URL = "postgresql://dbuser:dbpass@railway-internal.railway.app:6543/omicterms_prod"


def _settings(**overrides) -> Settings:
    """Build Settings with all DATABASE_* sources cleared except DATABASE_URL,
    so the parse result is unambiguous (env/.env in CI or local also inject
    discrete fields; monkeypatch removes them per-test)."""
    import os

    names = [
        "DATABASE_URL",
        "DATABASE_HOST",
        "DATABASE_PORT",
        "DATABASE_USERNAME",
        "DATABASE_PASSWORD",
        "DATABASE_NAME",
    ]
    saved = {name: os.environ.pop(name, None) for name in names}
    try:
        return Settings(**overrides)
    finally:
        for name, value in saved.items():
            if value is not None:
                os.environ[name] = value


def test_database_url_is_decomposed_into_discrete_fields():
    settings = _settings(
        DATABASE_URL=_BASE_URL,
        SECRET_KEY="test-secret-key-not-for-production",
        FIRST_SUPERUSER="test@example.com",
        FIRST_SUPERUSER_PASSWORD="test-password-123",
    )
    assert settings.DATABASE_HOST == "railway-internal.railway.app"
    assert settings.DATABASE_PORT == 6543
    assert settings.DATABASE_USERNAME == "dbuser"
    assert settings.DATABASE_PASSWORD == "dbpass"
    assert settings.DATABASE_NAME == "omicterms_prod"
    assert str(settings.DATABASE_URI).startswith("postgresql+psycopg://dbuser:dbpass@")


def test_database_url_without_port_defaults_to_5432():
    settings = _settings(
        DATABASE_URL="postgresql://u:p@host.internal/omicterms",
        SECRET_KEY="test-secret-key-not-for-production",
        FIRST_SUPERUSER="test@example.com",
        FIRST_SUPERUSER_PASSWORD="test-password-123",
    )
    assert settings.DATABASE_PORT == 5432
    assert settings.DATABASE_NAME == "omicterms"


def test_database_url_percent_encoded_credentials_are_unquoted():
    settings = _settings(
        DATABASE_URL="postgresql://u%40mail:p%40ss@host.internal/db",
        SECRET_KEY="test-secret-key-not-for-production",
        FIRST_SUPERUSER="test@example.com",
        FIRST_SUPERUSER_PASSWORD="test-password-123",
    )
    assert settings.DATABASE_USERNAME == "u@mail"
    assert settings.DATABASE_PASSWORD == "p@ss"


def test_database_url_with_non_postgres_scheme_is_rejected():
    with pytest.raises(ValidationError):
        _settings(
            DATABASE_URL="mysql://u:p@host/db",
            SECRET_KEY="test-secret-key-not-for-production",
            FIRST_SUPERUSER="test@example.com",
            FIRST_SUPERUSER_PASSWORD="test-password-123",
        )


def test_database_url_takes_precedence_over_discrete_fields():
    settings = _settings(
        DATABASE_URL=_BASE_URL,
        DATABASE_HOST="localhost",
        DATABASE_PORT=5432,
        DATABASE_USERNAME="compose-user",
        DATABASE_PASSWORD="compose-pass",
        DATABASE_NAME="compose-db",
        SECRET_KEY="test-secret-key-not-for-production",
        FIRST_SUPERUSER="test@example.com",
        FIRST_SUPERUSER_PASSWORD="test-password-123",
    )
    assert settings.DATABASE_HOST == "railway-internal.railway.app"
    assert settings.DATABASE_USERNAME == "dbuser"


def test_discrete_fields_still_work_without_database_url():
    settings = _settings(
        DATABASE_HOST="localhost",
        DATABASE_PORT=5437,
        DATABASE_USERNAME="u",
        DATABASE_PASSWORD="p",
        DATABASE_NAME="db",
        SECRET_KEY="test-secret-key-not-for-production",
        FIRST_SUPERUSER="test@example.com",
        FIRST_SUPERUSER_PASSWORD="test-password-123",
    )
    assert settings.DATABASE_HOST == "localhost"
    assert settings.DATABASE_PORT == 5437
    assert str(settings.DATABASE_URI).startswith("postgresql+psycopg://u:p@localhost:5437/db")
