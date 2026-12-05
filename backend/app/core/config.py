from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # App
    app_name: str = "KnowAss"
    app_env: str = "development"
    app_debug: bool = True
    api_port: int = 8000
    web_port: int = 3000
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://localhost:5173"]
    )
    auto_migrate: bool = True

    # 限流（单进程内存滑动窗口；多副本部署需换成网关/Redis 限流）
    rate_limit_enabled: bool = True
    rate_limit_chat_per_minute: int = 60
    rate_limit_upload_per_minute: int = 20

    # Security
    jwt_secret: str = "change-me-to-a-long-random-string"
    jwt_algorithm: str = "HS256"
    jwt_access_ttl_minutes: int = 60
    jwt_refresh_ttl_days: int = 14
    encryption_key: str = ""
    admin_username: str = "admin"
    admin_password: str = "changeme"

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

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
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

    @property
    def upload_dir(self) -> Path:
        return Path(self.storage_dir) / "uploads"

    @property
    def cache_dir(self) -> Path:
        return Path(self.storage_dir) / "cache"

    @property
    def collected_dir(self) -> Path:
        return Path(self.storage_dir) / "collected"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
