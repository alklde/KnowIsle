from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.db.models import Workspace
from app.providers.base import SearchHit
from app.providers.lexical import reciprocal_rank_fusion
from app.providers.registry import build_embedding, build_reranker, build_vectorstore
from app.services.provider_service import resolve_provider_configs

logger = get_logger(__name__)


async def retrieve(
    db: AsyncSession,
    workspace: Workspace,
    query: str,
    *,
    top_n: int | None = None,
    score_threshold: float | None = None,
    dense_weight: float | None = None,
    keyword_weight: float | None = None,
    rerank_candidates: int | None = None,
) -> tuple[list[SearchHit], dict]:
    configs = await resolve_provider_configs(db, workspace.id)
    embedder = build_embedding(configs["embedding"])
    vectorstore = build_vectorstore(configs["vectorstore"])
    reranker = build_reranker(configs["reranker"])

    top_n = top_n or workspace.top_n
    threshold = (
        workspace.similarity_threshold if score_threshold is None else score_threshold
    )
    query_vector = await embedder.embed_query(query)

    candidate_limit = max(
        rerank_candidates or workspace.rerank_candidates or top_n * 4, top_n, 1
    )
    candidates = await vectorstore.search(
        workspace.vector_collection,
        query_vector,
        top_k=candidate_limit,
        score_threshold=threshold if threshold > 0 else None,
    )
    if workspace.hybrid_enabled:
        lexical_candidates = await vectorstore.keyword_search(
            workspace.vector_collection,
            query,
            top_k=candidate_limit,
        )
        candidates = reciprocal_rank_fusion(
            candidates,
            lexical_candidates,
            limit=candidate_limit,
            dense_weight=(
                workspace.hybrid_dense_weight if dense_weight is None else dense_weight
            ),
            keyword_weight=(
                workspace.hybrid_keyword_weight
                if keyword_weight is None
                else keyword_weight
            ),
        )

    seen: set[tuple[str, int]] = set()
    deduped: list[SearchHit] = []
    for hit in candidates:
        key = (str(hit.payload.get("document_id", "")), int(hit.payload.get("chunk_index", 0)))
        if key in seen:
            continue
        seen.add(key)
        deduped.append(hit)

    if workspace.rerank_enabled:
        deduped = await reranker.rerank(query, deduped, top_n)
    else:
        deduped = deduped[:top_n]

    logger.debug(
        "retrieved %s hits for workspace %s (threshold=%s, hybrid=%s, rerank=%s)",
        len(deduped),
        workspace.id,
        threshold,
        workspace.hybrid_enabled,
        workspace.rerank_enabled,
    )
    return deduped, configs
