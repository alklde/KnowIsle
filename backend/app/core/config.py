from __future__ import annotations

import socket
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[3]

_KNOWN_WEAK_SECRETS = {
    "",
    "change-me",
    "changeme",
    "change-me-to-a-long-random-string",
    "secret",
    "test-secret-key",
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # App
    app_name: str = "KnowAss"
    app_env: Literal["development", "test", "production"] = "development"
    app_debug: bool = True
    api_port: int = 8000
    web_port: int = 3000
    instance_id: str = Field(default_factory=socket.gethostname)
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://localhost:5173"]
    )
    trusted_hosts: Annotated[list[str], NoDecode] = Field(default_factory=lambda: ["*"])
    auto_migrate: bool = True
    log_format: Literal["text", "json"] = "text"

    # Registration boundary. Keep closed by default; the first user is still
    # allowed so a fresh private deployment can bootstrap itself.
    allow_registration: bool = False
    registration_invite_code: str = ""

    # Rate limiting. Redis is required for multi-replica deployments; the
    # in-process limiter is only a development/test fallback.
    rate_limit_enabled: bool = True
    rate_limit_backend: Literal["redis", "memory"] = "redis"
    rate_limit_chat_per_minute: int = 60
    rate_limit_upload_per_minute: int = 20
    rate_limit_window_seconds: int = 60

    # Observability
    metrics_enabled: bool = True
    metrics_token: str = ""
    metrics_path: str = "/metrics"

    # Security
    jwt_secret: str = ""
    jwt_algorithm: str = "HS256"
    jwt_access_ttl_minutes: int = 60
    jwt_refresh_ttl_days: int = 14
    encryption_key: str = ""
    encryption_key_previous: str = ""
    admin_username: str = "admin"
    admin_password: str = ""

    # Database / cache
    database_url: str = "postgresql+asyncpg://knowass:change-me@localhost:5432/knowass"
    redis_url: str = "redis://localhost:6379/0"
    qdrant_url: str = "http://localhost:6333"
    qdrant_api_key: str = ""

    # LLM
    llm_provider: str = "openai_compatible"
    llm_base_url: str = "http://localhost:11434/v1"
    llm_model: str = "qwen2.5:7b"
    llm_api_key: str = "not-needed"
    llm_temperature: float = 0.2
    llm_max_tokens: int = 2048
    llm_vision_enabled: bool = False

    # Embedding
    embedding_provider: str = "ollama"
    embedding_base_url: str = "http://localhost:11434"
    embedding_model: str = "nomic-embed-text"
    embedding_api_key: str = ""
    embedding_dim: int = 768
    embedding_batch_size: int = 16

    # Vector / rerank
    vectorstore_provider: str = "qdrant"
    reranker_provider: str = "none"
    reranker_model: str = "BAAI/bge-reranker-base"

    # Audio / rerank runtime
    whisper_model: str = "small"
    whisper_device: str = "auto"
    whisper_compute_type: str = "int8"
    whisper_language: str = ""

    # MCP
    mcp_timeout_seconds: float = 60.0
    mcp_call_retries: int = 1
    mcp_tool_cache_ttl: int = 300

    # Collectors
    collector_user_agent: str = "KnowAss-Collector/1.0"
    collector_timeout_seconds: float = 30.0
    collector_max_bytes: int = 5_000_000
    collector_max_pages: int = 10
    collector_allow_private_urls: bool = False
    github_token: str = ""
    youtube_languages: str = "zh-Hans,zh,en"
    rss_max_items: int = 20
    gitlab_token: str = ""
    gitlab_base_url: str = "https://gitlab.com"

    # Scheduled collection
    sync_enabled: bool = True
    sync_min_interval_minutes: int = 15
    sync_batch_size: int = 20

    # Data governance
    audit_retention_days: int = 365
    max_workspace_documents: int = 1000
    max_workspace_storage_mb: int = 10240

    # Chat images (vision)
    chat_image_max_mb: int = 10
    chat_image_allowed_types: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["image/jpeg", "image/png", "image/webp", "image/gif"]
    )

    # Storage
    storage_dir: str = str(BASE_DIR / "storage")
    max_upload_mb: int = 100

    # RAG defaults
    default_chunk_size: int = 1000
    default_chunk_overlap: int = 150
    default_top_n: int = 5
    default_similarity_threshold: float = 0.2
    default_max_context_tokens: int = 3000
    default_history_max_tokens: int = 2000

    @field_validator("cors_origins", "trusted_hosts", "chat_image_allowed_types", mode="before")
    @classmethod
    def _split_csv(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @field_validator("storage_dir", mode="after")
    @classmethod
    def _abs_storage(cls, value: str) -> str:
        path = Path(value)
        if not path.is_absolute():
            path = BASE_DIR / path
        return str(path.resolve())

    @model_validator(mode="after")
    def _validate_production_safety(self) -> Settings:
        if len(self.jwt_secret.strip()) < 32 or self.jwt_secret in _KNOWN_WEAK_SECRETS:
            raise ValueError(
                "JWT_SECRET must be set to a unique random value of at least 32 characters"
            )
        if not self.encryption_key.strip():
            raise ValueError(
                "ENCRYPTION_KEY must be set (generate one with scripts/generate_secrets.py)"
            )
        if self.app_env == "production":
            if self.app_debug:
                raise ValueError("APP_DEBUG must be false in production")
            if self.admin_password == "changeme":
                raise ValueError(
                    "ADMIN_PASSWORD must not use the default value in production; "
                    "leave it empty after the first admin has been created"
                )
            if "*" in self.trusted_hosts:
                raise ValueError("TRUSTED_HOSTS must not contain '*' in production")
            if "*" in self.cors_origins:
                raise ValueError("CORS_ORIGINS must not contain '*' in production")
            if self.auto_migrate:
                raise ValueError(
                    "AUTO_MIGRATE must be false in production; run alembic upgrade head explicitly"
                )
        return self

    def trusted_host_list(self) -> list[str]:
        return [host.strip() for host in self.trusted_hosts if host.strip()]

    @property
    def upload_dir(self) -> Path:
        return Path(self.storage_dir) / "uploads"

    @property
    def cache_dir(self) -> Path:
        return Path(self.storage_dir) / "cache"

    @property
    def collected_dir(self) -> Path:
        return Path(self.storage_dir) / "collected"

    @property
    def chat_image_dir(self) -> Path:
        return Path(self.storage_dir) / "chat_images"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
