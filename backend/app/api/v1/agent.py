from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.agent.tools import ToolContext, ToolRegistry, build_builtin_tools
from app.core.deps import get_current_user, require_role
from app.db.models import AgentRun, User, Workspace
from app.db.session import get_db
from app.schemas.schemas import AgentRunOut, AgentToolOut

router = APIRouter(tags=["agent"])


@router.get(
    "/workspaces/{workspace_id}/agent/tools", response_model=list[AgentToolOut]
)
async def list_tools(
    workspace: Workspace = Depends(require_role("member")),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[AgentToolOut]:
    registry = ToolRegistry(ToolContext(db=db, workspace=workspace, user_id=user.id))
    build_builtin_tools(registry)
    return [
        AgentToolOut(
            name=spec["function"]["name"],
            description=spec["function"]["description"],
            parameters=spec["function"]["parameters"],
        )
        for spec in registry.specs()
    ]


@router.get("/agent/runs", response_model=list[AgentRunOut])
async def list_runs(
    workspace_id: str | None = None,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[AgentRun]:
    query = (
        select(AgentRun)
        .options(selectinload(AgentRun.steps))
        .order_by(AgentRun.created_at.desc())
        .limit(100)
    )
    if user.role != "admin":
        query = query.where(AgentRun.user_id == user.id)
    if workspace_id:
        query = query.where(AgentRun.workspace_id == workspace_id)
    result = await db.execute(query)
    return list(result.scalars())


@router.get("/agent/runs/{run_id}", response_model=AgentRunOut)
async def get_run(
    run_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> AgentRun:
    result = await db.execute(
        select(AgentRun).options(selectinload(AgentRun.steps)).where(AgentRun.id == run_id)
    )
    run = result.scalar_one_or_none()
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "agent run not found")
    if run.user_id != user.id and user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "no access to run")
    return run
