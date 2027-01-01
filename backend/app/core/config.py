from functools import lru_cache
from pathlib import Path

from pydantic_settings import (
    BaseSettings,
    SettingsConfigDict,
)

# ==========================================================
# Environment
# ==========================================================

BASE_DIR = Path(__file__).resolve().parent.parent.parent

ENV_FILE = BASE_DIR / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ======================================================
    # App
    # ======================================================

    APP_NAME: str = "Nexara"
    APP_ENV: str = "development"
    DEBUG: bool = True
    LOG_LEVEL: str = "INFO"
    SENTRY_DSN: str = ""

    # ======================================================
    # Database
    # ======================================================

    DATABASE_URL: str

    # SQLAlchemy query logging. Kept separate from DEBUG so a dev
    # can watch SQL without switching on DEBUG (which also enables
    # other things); prod must leave it off.
    DB_ECHO: bool = False

    # Optional separate URL for Alembic migrations. The RLS
    # policies and SECURITY DEFINER helpers must be created by
    # the schema owner (a superuser), which the least-privilege
    # application role deliberately is not. Falls back to
    # DATABASE_URL when unset (e.g. Docker, where the backend
    # connects as the owner).
    DATABASE_MIGRATION_URL: str | None = None

    # ======================================================
    # JWT
    # ======================================================

    SECRET_KEY: str = ""
    JWT_ALGORITHM: str = "HS256"

    JWT_PRIVATE_KEY: str = ""
    JWT_PUBLIC_KEY: str = ""

    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 30
    TWO_FA_TOKEN_EXPIRE_MINUTES: int = 10

    # ======================================================
    # Cookies (refresh token transport)
    # ======================================================

    COOKIE_SECURE: bool = False
    COOKIE_SAMESITE: str = "strict"
    COOKIE_DOMAIN: str | None = None

    # ======================================================
    # CORS / Hosts
    # ======================================================

    CORS_ORIGINS: str = (
        "http://localhost:5173,http://127.0.0.1:5173,https://localhost,capacitor://localhost"
    )
    ALLOWED_HOSTS: str = "*"

    # ======================================================
    # Frontend (link emails point back to the app)
    # ======================================================

    FRONTEND_URL: str = "http://localhost:5173"

    # ======================================================
    # Redis (rate limiting; falls back to in-memory)
    # ======================================================

    REDIS_URL: str | None = None

    # ======================================================
    # Cloudflare Turnstile (CAPTCHA on auth endpoints)
    # ======================================================

    TURNSTILE_SECRET_KEY: str = ""

    # ======================================================
    # SMTP
    # ======================================================

    SMTP_HOST: str
    SMTP_PORT: int

    SMTP_USERNAME: str
    SMTP_PASSWORD: str

    SMTP_FROM_EMAIL: str
    SMTP_FROM_NAME: str

    # Gmail (port 587) uses STARTTLS. A plain SMTP sink (or the
    # test suite) can disable it explicitly.
    SMTP_STARTTLS: bool = True

    # ======================================================
    # WebRTC calls (STUN/TURN ICE servers)
    #
    # STUN is free and public; TURN is needed when both peers
    # sit behind symmetric NATs. When TURN_URLS is empty the
    # API only returns the public STUN server (calls may fail
    # for restricted networks). Format: "turn:host:3478?transport=udp"
    # (comma-separated for multiple relays).
    # ======================================================

    TURN_URLS: str = ""
    TURN_USERNAME: str = ""
    TURN_PASSWORD: str = ""

    # When set, /call/config mints short-lived per-user TURN
    # credentials (coturn REST / HMAC with `use-auth-secret`) instead
    # of handing every authenticated user the shared static pair.
    # Overrides TURN_USERNAME/TURN_PASSWORD for the minted users.
    TURN_SECRET: str = ""

    # ======================================================
    # Request body limit (bytes)
    #
    # Hard ceiling on the size of any single HTTP request body.
    # File uploads are streamed to disk (and each route enforces
    # its own tighter size cap), so this is a final memory-DoS
    # backstop rather than a per-route setting. It must be at
    # least as large as the biggest permitted upload (video /
    # encrypted: 500 MB) plus multipart overhead.
    # ======================================================

    MAX_REQUEST_BODY_SIZE: int = 550 * 1024 * 1024

    # Background orphan-attachment sweep interval (seconds). 0 disables
    # the periodic task; the boot sweep in app.main still runs.
    ORPHAN_SWEEP_INTERVAL_SECONDS: int = 21600


def validate_production_settings(instance: Settings) -> None:
    """Raise when a production deployment is missing required hardening."""

    if instance.APP_ENV != "production":
        return

    problems = []

    if instance.DEBUG:
        problems.append("DEBUG must be false in production")

    has_es256 = bool(instance.JWT_PRIVATE_KEY and instance.JWT_PUBLIC_KEY)

    if not has_es256:
        if (
            not instance.SECRET_KEY
            or instance.SECRET_KEY == "CHANGE_ME"  # noqa: S105 - placeholder
            or len(instance.SECRET_KEY) < 32
        ):
            problems.append(
                "SECRET_KEY must be a random value of at "
                "least 32 characters, or set JWT_PRIVATE_KEY "
                "/ JWT_PUBLIC_KEY for ES256"
            )

    if instance.ALLOWED_HOSTS == "*":
        problems.append("ALLOWED_HOSTS must be pinned to real hostnames in production")

    if not instance.COOKIE_SECURE:
        problems.append("COOKIE_SECURE must be true in production (HTTPS only)")

    if not all(
        [
            instance.SMTP_HOST,
            instance.SMTP_USERNAME,
            instance.SMTP_PASSWORD,
        ]
    ):
        problems.append("SMTP_HOST, SMTP_USERNAME, SMTP_PASSWORD are required in production")

    if problems:
        raise RuntimeError("Invalid production configuration:\n  - " + "\n  - ".join(problems))


def turn_config_problems(instance: Settings) -> list[str]:
    """Return human-readable warnings for an unreachable/placeholder TURN setup."""

    problems = []

    for url in [u.strip() for u in instance.TURN_URLS.split(",") if u.strip()]:
        # "turn:host:3478?transport=udp" / "turns://host:5349"
        rest = url.split(":", 1)[1] if ":" in url else url
        host = (
            rest.lstrip("/").split("?", 1)[0].split("/", 1)[0].rsplit("@", 1)[-1].split(":", 1)[0]
        )
        if host in ("localhost", "127.0.0.1", "::1", "[::1]"):
            problems.append(
                f"TURN URL {url!r} points at loopback: only clients on this "
                "machine can use it. Set TURN_URLS to a LAN/public address."
            )

    if instance.TURN_URLS.strip() and instance.TURN_SECRET.startswith("CHANGE_ME"):
        problems.append(
            "TURN_SECRET is still the placeholder from .env.example: minted "
            "TURN credentials will be rejected by coturn. Generate a real one."
        )

    return problems


def validate_turn_configuration(instance: Settings) -> None:
    """Raise when production TURN is configured with a broken relay setup."""

    problems = turn_config_problems(instance)
    if problems:
        raise RuntimeError("Invalid TURN configuration:\n  - " + "\n  - ".join(problems))


@lru_cache
def get_settings():
    instance = Settings()
    validate_production_settings(instance)
    return instance


settings = get_settings()
