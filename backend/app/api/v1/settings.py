from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user, require_role
from app.db.models import User
from app.db.session import get_db
from app.providers.base import ChatMessage, SearchHit
from app.providers.catalog import provider_catalog
from app.providers.registry import (
    build_embedding,
    build_llm,
    build_reranker,
    build_vectorstore,
)
from app.schemas.schemas import (
    ProviderSettingsIn,
    ProviderSettingsOut,
    ProviderTestIn,
    ProviderTestOut,
)
from app.services.audit import record_audit
from app.services.provider_service import (
    mask_config,
    resolve_provider_configs,
    save_provider_configs,
)

router = APIRouter(prefix="/settings", tags=["settings"])


def _kind_dict(config: dict) -> dict:
    masked = mask_config(config)
    return masked


@router.get("/providers/catalog")
async def get_provider_catalog(
    user: User = Depends(get_current_user),
) -> dict:
    return provider_catalog()


@router.get("/providers", response_model=ProviderSettingsOut)
async def get_providers(
    scope: str = "global",
    workspace_id: str | None = None,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ProviderSettingsOut:
    if scope == "workspace":
        if not workspace_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "workspace_id is required")
        await require_role("member")(workspace_id, db, user)
    configs = await resolve_provider_configs(
        db, workspace_id if scope == "workspace" else None
    )
    return ProviderSettingsOut(
        scope=scope,
        workspace_id=workspace_id,
        llm=_kind_dict(configs["llm"]),
        embedding=_kind_dict(configs["embedding"]),
        vectorstore=_kind_dict(configs["vectorstore"]),
        reranker=_kind_dict(configs["reranker"]),
    )


@router.put("/providers", response_model=ProviderSettingsOut)
async def update_providers(
    payload: ProviderSettingsIn,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ProviderSettingsOut:
    if payload.scope == "workspace":
        if not payload.workspace_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "workspace_id is required")
        await require_role("admin")(payload.workspace_id, db, user)
    elif user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "admin privileges required")

    try:
        await save_provider_configs(db, payload)
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    await record_audit(
        db,
        user_id=user.id,
        action="settings.providers.update",
        target=payload.scope,
        detail={"workspace_id": payload.workspace_id},
    )
    configs = await resolve_provider_configs(
        db, payload.workspace_id if payload.scope == "workspace" else None
    )
    return ProviderSettingsOut(
        scope=payload.scope,
        workspace_id=payload.workspace_id,
        llm=_kind_dict(configs["llm"]),
        embedding=_kind_dict(configs["embedding"]),
        vectorstore=_kind_dict(configs["vectorstore"]),
        reranker=_kind_dict(configs["reranker"]),
    )


@router.post("/providers/test", response_model=ProviderTestOut)
async def test_provider(
    payload: ProviderTestIn,
    user: User = Depends(get_current_user),
) -> ProviderTestOut:
    config = {
        "provider": payload.config.provider,
        "base_url": payload.config.base_url,
        "model": payload.config.model,
        "api_key": payload.config.api_key or "",
        **payload.config.extra,
    }
    config = {k: v for k, v in config.items() if v is not None}
    try:
        if payload.kind == "llm":
            llm = build_llm(config)
            models = await llm.list_models()
            await llm.chat([ChatMessage(role="user", content="ping")], max_tokens=8)
            return ProviderTestOut(ok=True, detail="llm reachable", models=models)
        if payload.kind == "embedding":
            embedder = build_embedding(config)
            vector = await embedder.embed_query("ping")
            models = await embedder.list_models()
            return ProviderTestOut(
                ok=True, detail=f"embedding dim={len(vector)}", models=models
            )
        if payload.kind == "vectorstore":
            store = build_vectorstore(config)
            await store.ensure_collection("knowass_healthcheck", 4)
            await store.delete_collection("knowass_healthcheck")
            return ProviderTestOut(ok=True, detail="vector store reachable")
        if payload.kind == "reranker":
            reranker = build_reranker(config)
            if (config.get("provider") or "none") == "cohere":
                await reranker.rerank(
                    "ping",
                    [SearchHit(id="healthcheck", score=0.0, payload={"text": "ping"})],
                    1,
                )
            return ProviderTestOut(ok=True, detail="reranker configured")
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"unknown kind: {payload.kind}")
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        return ProviderTestOut(ok=False, detail=str(exc))


@router.get("/models")
async def list_models(
    workspace_id: str | None = None,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    if workspace_id:
        await require_role("member")(workspace_id, db, user)
    configs = await resolve_provider_configs(db, workspace_id)
    llm = build_llm(configs["llm"])
    embedder = build_embedding(configs["embedding"])
    return {
        "llm": await llm.list_models(),
        "embedding": await embedder.list_models(),
    }
