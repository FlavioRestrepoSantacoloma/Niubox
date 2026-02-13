"""Centralized configuration loaded from env vars, config.yaml, or defaults."""
from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

import yaml
from pydantic import Field
from pydantic_settings import BaseSettings

logger = logging.getLogger(__name__)

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent


def _load_yaml_config() -> dict[str, Any]:
    """Load config.yaml if it exists, else config.example.yaml for defaults."""
    for name in ("config.yaml", "config.example.yaml"):
        path = _PROJECT_ROOT / name
        if path.exists():
            with open(path) as f:
                return yaml.safe_load(f) or {}
    return {}


_yaml = _load_yaml_config()


def _yget(*keys: str, default: Any = None) -> Any:
    """Drill into nested YAML dict."""
    node = _yaml
    for k in keys:
        if isinstance(node, dict):
            node = node.get(k)
        else:
            return default
    return node if node is not None else default


class SchedulingSettings(BaseSettings):
    media_interval_hours: int = Field(
        default=int(os.getenv("MEDIA_INTERVAL_HOURS", _yget("scheduling", "media_interval_hours", default=3)))
    )
    regulatory_interval_hours: int = Field(
        default=int(os.getenv("REGULATORY_INTERVAL_HOURS", _yget("scheduling", "regulatory_interval_hours", default=3)))
    )
    digest_interval_hours: int = Field(
        default=int(os.getenv("DIGEST_INTERVAL_HOURS", _yget("scheduling", "digest_interval_hours", default=3)))
    )
    daily_recap_time: str = Field(
        default=os.getenv("DAILY_RECAP_TIME", _yget("scheduling", "daily_recap_time", default="18:00"))
    )
    timezone: str = Field(
        default=os.getenv("TIMEZONE", _yget("scheduling", "timezone", default="America/Bogota"))
    )


class OpenAISettings(BaseSettings):
    api_key: str = Field(default=os.getenv("OPENAI_API_KEY", _yget("openai", "api_key", default="")))
    classify_model: str = Field(
        default=os.getenv("OPENAI_CLASSIFY_MODEL", _yget("openai", "classify_model", default="gpt-4o-mini"))
    )
    summarize_model: str = Field(
        default=os.getenv("OPENAI_SUMMARIZE_MODEL", _yget("openai", "summarize_model", default="gpt-4o"))
    )
    embedding_model: str = Field(
        default=os.getenv("OPENAI_EMBEDDING_MODEL", _yget("openai", "embedding_model", default="text-embedding-3-small"))
    )
    max_retries: int = Field(default=int(os.getenv("OPENAI_MAX_RETRIES", _yget("openai", "max_retries", default=3))))
    temperature: float = Field(default=float(os.getenv("OPENAI_TEMPERATURE", _yget("openai", "temperature", default=0.1))))
    max_batch_size: int = Field(
        default=int(os.getenv("OPENAI_MAX_BATCH_SIZE", _yget("openai", "max_batch_size", default=20)))
    )
    daily_cost_limit_usd: float = Field(
        default=float(os.getenv("OPENAI_DAILY_COST_LIMIT", _yget("openai", "daily_cost_limit_usd", default=10.0)))
    )


class SupabaseSettings(BaseSettings):
    url: str = Field(default=os.getenv("SUPABASE_URL", _yget("supabase", "url", default="")))
    service_role_key: str = Field(
        default=os.getenv("SUPABASE_SERVICE_ROLE_KEY", _yget("supabase", "service_role_key", default=""))
    )
    storage_bucket: str = Field(
        default=os.getenv("SUPABASE_STORAGE_BUCKET", _yget("supabase", "storage_bucket", default="niubox-intel"))
    )


class DatabaseSettings(BaseSettings):
    url: str = Field(default=os.getenv("DATABASE_URL", _yget("database", "url", default="")))


class GmailSettings(BaseSettings):
    oauth_client_id: str = Field(default=os.getenv("GMAIL_OAUTH_CLIENT_ID", _yget("gmail", "oauth_client_id", default="")))
    oauth_client_secret: str = Field(default=os.getenv("GMAIL_OAUTH_CLIENT_SECRET", _yget("gmail", "oauth_client_secret", default="")))
    refresh_token: str = Field(default=os.getenv("GMAIL_REFRESH_TOKEN", _yget("gmail", "refresh_token", default="")))
    inbox_query: str = Field(
        default=os.getenv("GMAIL_INBOX_QUERY", _yget("gmail", "inbox_query", default="from:(googlealerts-noreply@google.com) newer_than:7d"))
    )


class SMTPSettings(BaseSettings):
    host: str = Field(default=os.getenv("SMTP_HOST", _yget("smtp", "host", default="")))
    port: int = Field(default=int(os.getenv("SMTP_PORT", _yget("smtp", "port", default=587))))
    user: str = Field(default=os.getenv("SMTP_USER", _yget("smtp", "user", default="")))
    password: str = Field(default=os.getenv("SMTP_PASS", _yget("smtp", "password", default="")))
    from_address: str = Field(default=os.getenv("SMTP_FROM", _yget("smtp", "from_address", default="")))
    use_tls: bool = Field(default=True)


class NotificationSettings(BaseSettings):
    media_recipients: list[str] = Field(
        default_factory=lambda: (
            os.getenv("MEDIA_DIGEST_TO", "").split(",")
            if os.getenv("MEDIA_DIGEST_TO")
            else _yget("notifications", "media_recipients", default=["team@niubox.legal"])
        )
    )
    regulatory_recipients: list[str] = Field(
        default_factory=lambda: (
            os.getenv("REGULATORY_DIGEST_TO", "").split(",")
            if os.getenv("REGULATORY_DIGEST_TO")
            else _yget("notifications", "regulatory_recipients", default=["team@niubox.legal"])
        )
    )
    admin_recipients: list[str] = Field(
        default_factory=lambda: (
            os.getenv("ADMIN_EMAIL_TO", "").split(",")
            if os.getenv("ADMIN_EMAIL_TO")
            else _yget("notifications", "admin_recipients", default=["admin@niubox.legal"])
        )
    )
    send_empty_digest: bool = Field(
        default=os.getenv("SEND_EMPTY_DIGEST", str(_yget("notifications", "send_empty_digest", default=False))).lower() in ("true", "1", "yes")
    )
    include_maybe: bool = Field(
        default=os.getenv("INCLUDE_MAYBE_IN_DIGEST", str(_yget("notifications", "include_maybe", default=True))).lower() in ("true", "1", "yes")
    )


class FreshnessSettings(BaseSettings):
    min_date: str = Field(default=os.getenv("DATA_MIN_DATE", _yget("freshness", "min_date", default="2026-01-01")))


class DedupeSettings(BaseSettings):
    embedding_similarity_threshold: float = Field(
        default=float(os.getenv("DEDUPE_SIMILARITY_THRESHOLD", _yget("dedupe", "embedding_similarity_threshold", default=0.90)))
    )
    fuzzy_title_threshold: int = Field(
        default=int(os.getenv("DEDUPE_FUZZY_TITLE_THRESHOLD", _yget("dedupe", "fuzzy_title_threshold", default=85)))
    )
    time_window_hours: int = Field(
        default=int(os.getenv("DEDUPE_TIME_WINDOW_HOURS", _yget("dedupe", "time_window_hours", default=48)))
    )


class CrawlingSettings(BaseSettings):
    request_timeout: int = Field(default=int(os.getenv("CRAWL_TIMEOUT", _yget("crawling", "request_timeout", default=30))))
    retry_attempts: int = Field(default=int(os.getenv("CRAWL_RETRIES", _yget("crawling", "retry_attempts", default=3))))
    retry_backoff: float = Field(default=float(os.getenv("CRAWL_BACKOFF", _yget("crawling", "retry_backoff", default=2))))
    min_request_interval: float = Field(
        default=float(os.getenv("CRAWL_MIN_INTERVAL", _yget("crawling", "min_request_interval", default=2.0)))
    )
    user_agent: str = Field(
        default=os.getenv("CRAWL_USER_AGENT", _yget("crawling", "user_agent", default="NiuboxIntel/0.1 (+https://niubox.legal/bot)"))
    )


class FeedbackSettings(BaseSettings):
    endpoint_url: str = Field(default=os.getenv("FEEDBACK_ENDPOINT_URL", _yget("feedback", "endpoint_url", default="")))
    shared_token: str = Field(default=os.getenv("FEEDBACK_TOKEN", _yget("feedback", "shared_token", default="")))


class SourceToggles(BaseSettings):
    ministerio_trabajo: bool = Field(
        default=os.getenv("SOURCE_MINISTERIO_TRABAJO", str(_yget("sources", "ministerio_trabajo", "enabled", default=False))).lower() in ("true", "1", "yes")
    )
    sic: bool = Field(
        default=os.getenv("SOURCE_SIC", str(_yget("sources", "sic", "enabled", default=False))).lower() in ("true", "1", "yes")
    )
    urf: bool = Field(
        default=os.getenv("SOURCE_URF", str(_yget("sources", "urf", "enabled", default=False))).lower() in ("true", "1", "yes")
    )
    fontur: bool = Field(
        default=os.getenv("SOURCE_FONTUR", str(_yget("sources", "fontur", "enabled", default=False))).lower() in ("true", "1", "yes")
    )
    procolombia: bool = Field(
        default=os.getenv("SOURCE_PROCOLOMBIA", str(_yget("sources", "procolombia", "enabled", default=False))).lower() in ("true", "1", "yes")
    )
    adres: bool = Field(
        default=os.getenv("SOURCE_ADRES", str(_yget("sources", "adres", "enabled", default=False))).lower() in ("true", "1", "yes")
    )


class Settings:
    """Aggregate all settings sub-groups."""

    def __init__(self) -> None:
        self.scheduling = SchedulingSettings()
        self.openai = OpenAISettings()
        self.supabase = SupabaseSettings()
        self.database = DatabaseSettings()
        self.gmail = GmailSettings()
        self.smtp = SMTPSettings()
        self.notifications = NotificationSettings()
        self.freshness = FreshnessSettings()
        self.dedupe = DedupeSettings()
        self.crawling = CrawlingSettings()
        self.feedback = FeedbackSettings()
        self.sources = SourceToggles()


# Singleton
settings = Settings()


# ── Taxonomy constants ──────────────────────────────────────

RELEVANCE_TAGS: list[str] = [
    "Protección de datos y privacidad",
    "Ciberseguridad",
    "IA y gobernanza algorítmica",
    "Plataformas digitales y contenidos",
    "Comercio electrónico y marketplaces",
    "Telecomunicaciones y conectividad",
    "Firma electrónica e identidad digital",
    "Competencia y prácticas restrictivas",
    "Protección al consumidor",
    "Publicidad y marketing",
    "Propiedad intelectual y contenidos digitales",
    "Fintech y pagos",
    "Criptoactivos",
    "Transporte y logística",
    "Movilidad y servicios de transporte",
    "Regulación sanitaria y datos de salud",
    "Regulación laboral",
    "Procedimiento administrativo y sancionatorio",
    "Participación ciudadana / consultas públicas",
]

DOC_TYPES: list[str] = [
    "Decreto",
    "Resolución",
    "Circular / Carta circular",
    "Proyecto normativo / Borrador",
    "Acto administrativo",
    "Guía / Lineamiento",
    "Comunicado / Boletín",
]
