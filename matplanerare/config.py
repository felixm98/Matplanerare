"""Konfiguration – allt som skiljer mellan miljöer läses från miljövariabler."""

from __future__ import annotations

import os


def _bool(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _database_url() -> str:
    url = os.environ.get("DATABASE_URL", "sqlite:///matplanerare.db")
    # Render/Heroku ger "postgres://", SQLAlchemy vill ha "postgresql+psycopg://"
    if url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url[len("postgres://") :]
    elif url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://") :]
    return url


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY")
    SQLALCHEMY_DATABASE_URI = _database_url()
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}
    AUTO_MIGRATE = _bool("AUTO_MIGRATE", True)

    # Sessionscookie (signerad) – håller den anonyma användarens id i ett år
    PERMANENT_SESSION_LIFETIME = 60 * 60 * 24 * 365
    SESSION_COOKIE_NAME = "matplanerare"
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = _bool("SESSION_COOKIE_SECURE", True)

    # CSRF: token skickas i X-CSRFToken från fetch-wrappern i base.html
    WTF_CSRF_TIME_LIMIT = None
    WTF_CSRF_HEADERS = ["X-CSRFToken", "X-CSRF-Token"]

    # AI (Claude)
    ANTHROPIC_MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-opus-5-5")
    ANTHROPIC_EFFORT = os.environ.get("ANTHROPIC_EFFORT", "medium")
    ANTHROPIC_MATCH_EFFORT = os.environ.get("ANTHROPIC_MATCH_EFFORT", "low")
    ANTHROPIC_MAX_TOKENS = int(os.environ.get("ANTHROPIC_MAX_TOKENS", "64000"))
    AI_ENABLED = _bool("AI_ENABLED", True)

    # Livepriser från butikernas egna webbplatser
    LIVE_PRICES_ENABLED = _bool("LIVE_PRICES_ENABLED", True)
    STORE_HTTP_TIMEOUT = float(os.environ.get("STORE_HTTP_TIMEOUT", "10"))
    STORE_CACHE_TTL_SECONDS = int(os.environ.get("STORE_CACHE_TTL_SECONDS", str(6 * 3600)))
    STORE_MAX_CONCURRENCY = int(os.environ.get("STORE_MAX_CONCURRENCY", "4"))
    STORE_USER_AGENT = os.environ.get(
        "STORE_USER_AGENT", "Matplaneraren/2.0 (+https://github.com/felixm98/matplanerare)"
    )

    # Bakgrundsjobb – i tester körs de synkront
    JOBS_RUN_SYNC = _bool("JOBS_RUN_SYNC", False)
    JOBS_MAX_WORKERS = int(os.environ.get("JOBS_MAX_WORKERS", "2"))

    # Rate limiting
    RATELIMIT_STORAGE_URI = os.environ.get("RATELIMIT_STORAGE_URI", "memory://")
    RATELIMIT_HEADERS_ENABLED = True
    AI_RATE_LIMIT = os.environ.get("AI_RATE_LIMIT", "10 per hour")

    LOG_LEVEL = os.environ.get("LOG_LEVEL", "INFO")


class TestConfig(Config):
    TESTING = True
    SECRET_KEY = "test-secret"
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    SESSION_COOKIE_SECURE = False
    WTF_CSRF_ENABLED = False
    JOBS_RUN_SYNC = True
    LIVE_PRICES_ENABLED = False
    AI_ENABLED = False
    RATELIMIT_ENABLED = False
