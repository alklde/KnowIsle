from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import decrypt_secret, encrypt_secret
from app.db.models import ProviderConfig
from app.providers.registry import (
    default_embedding_config,
    default_llm_config,
    default_reranker_config,
    default_vectorstore_config,
)
from app.schemas.schemas import ProviderKindConfig, ProviderSettingsIn

KINDS = ("llm", "embedding", "vectorstore", "reranker")


def _defaults() -> dict[str, dict[str, Any]]:
    return {
        "llm": default_llm_config(),
        "embedding": default_embedding_config(),
        "vectorstore": default_vectorstore_config(),
        "reranker": default_reranker_config(),
    }


def _row_to_config(row: ProviderConfig) -> dict[str, Any]:
    config = dict(row.config or {})
    config["provider"] = row.provider
    if config.get("api_key"):
        try:
            config["api_key"] = decrypt_secret(config["api_key"])
        except Exception:
            config["api_key"] = ""
    return config


async def resolve_provider_configs(
    db: AsyncSession, workspace_id: str | None = None
) -> dict[str, dict[str, Any]]:
    configs = _defaults()
    result = await db.execute(
        select(ProviderConfig).where(
            ProviderConfig.scope == "global", ProviderConfig.workspace_id.is_(None)
        )
    )
    for row in result.scalars():
        if row.kind in configs:
            configs[row.kind] = {**configs[row.kind], **_row_to_config(row)}

    if workspace_id:
        result = await db.execute(
            select(ProviderConfig).where(
                ProviderConfig.scope == "workspace",
                ProviderConfig.workspace_id == workspace_id,
            )
        )
        for row in result.scalars():
            if row.kind in configs:
                configs[row.kind] = {**configs[row.kind], **_row_to_config(row)}
    return configs


def mask_config(config: dict[str, Any]) -> dict[str, Any]:
    masked = dict(config)
    key = masked.get("api_key")
    if key:
        masked["api_key"] = "***" if len(str(key)) <= 4 else f"***{str(key)[-4:]}"
    else:
        masked["api_key"] = ""
    return masked


async def save_provider_configs(db: AsyncSession, payload: ProviderSettingsIn) -> None:
    scope = payload.scope or "global"
    workspace_id = payload.workspace_id if scope == "workspace" else None
    if scope == "workspace" and not workspace_id:
        raise ValueError("workspace_id is required for workspace scope")

    for kind in KINDS:
        kind_cfg: ProviderKindConfig | None = getattr(payload, kind)
        if kind_cfg is None:
            continue
        config = {"base_url": kind_cfg.base_url, "model": kind_cfg.model, **kind_cfg.extra}
        if kind == "vectorstore":
            config.setdefault("url", kind_cfg.base_url)
        if kind_cfg.api_key:
            config["api_key"] = encrypt_secret(kind_cfg.api_key)
        config = {k: v for k, v in config.items() if v is not None}

        result = await db.execute(
            select(ProviderConfig).where(
                ProviderConfig.scope == scope,
                ProviderConfig.workspace_id == workspace_id,
                ProviderConfig.kind == kind,
            )
        )
        row = result.scalar_one_or_none()
        if row is None:
            row = ProviderConfig(
                scope=scope,
                workspace_id=workspace_id,
                kind=kind,
                provider=kind_cfg.provider,
                config=config,
            )
            db.add(row)
        else:
            row.provider = kind_cfg.provider
            merged = dict(row.config or {})
            merged.update(config)
            row.config = merged
    await db.commit()
