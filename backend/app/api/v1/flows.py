from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user, require_role
from app.core.ratelimit import rate_limit
from app.db.models import AgentFlow, User, Workspace
from app.db.session import get_db
from app.schemas.schemas import AgentFlowIn, AgentFlowOut, FlowRunIn, FlowRunOut
from app.services.audit import record_audit
from app.services.flow_service import run_flow, validate_flow

router = APIRouter(prefix="/workspaces/{workspace_id}/flows", tags=["flows"])


def _nodes(payload: AgentFlowIn) -> list[dict]:
    return [node.model_dump() for node in payload.nodes]


def _edges(payload: AgentFlowIn) -> list[dict]:
    return [edge.model_dump() for edge in payload.edges]


@router.get("", response_model=list[AgentFlowOut])
async def list_flows(
    db: AsyncSession = Depends(get_db),
    workspace: Workspace = Depends(require_role("member")),
) -> list[AgentFlow]:
    result = await db.execute(
        select(AgentFlow)
        .where(AgentFlow.workspace_id == workspace.id)
        .order_by(AgentFlow.created_at.desc())
    )
    return list(result.scalars())


@router.post("", response_model=AgentFlowOut, status_code=status.HTTP_201_CREATED)
async def create_flow(
    payload: AgentFlowIn,
    db: AsyncSession = Depends(get_db),
    workspace: Workspace = Depends(require_role("admin")),
    user: User = Depends(get_current_user),
) -> AgentFlow:
    try:
        validate_flow(_nodes(payload), _edges(payload))
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    flow = AgentFlow(
        workspace_id=workspace.id,
        created_by=user.id,
        name=payload.name,
        description=payload.description,
        nodes=_nodes(payload),
        edges=_edges(payload),
        enabled=payload.enabled,
    )
    db.add(flow)
    await db.commit()
    await db.refresh(flow)
    await record_audit(
        db, user_id=user.id, action="flow.create", target=flow.id, detail={"name": flow.name}
    )
    return flow


@router.get("/{flow_id}", response_model=AgentFlowOut)
async def get_flow(
    flow_id: str,
    db: AsyncSession = Depends(get_db),
    workspace: Workspace = Depends(require_role("member")),
) -> AgentFlow:
    return await _get(db, workspace, flow_id)


@router.put("/{flow_id}", response_model=AgentFlowOut)
async def update_flow(
    flow_id: str,
    payload: AgentFlowIn,
    db: AsyncSession = Depends(get_db),
    workspace: Workspace = Depends(require_role("admin")),
    user: User = Depends(get_current_user),
) -> AgentFlow:
    flow = await _get(db, workspace, flow_id)
    try:
        validate_flow(_nodes(payload), _edges(payload))
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    flow.name = payload.name
    flow.description = payload.description
    flow.nodes = _nodes(payload)
    flow.edges = _edges(payload)
    flow.enabled = payload.enabled
    await db.commit()
    await db.refresh(flow)
    await record_audit(db, user_id=user.id, action="flow.update", target=flow.id)
    return flow


@router.delete("/{flow_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_flow(
    flow_id: str,
    db: AsyncSession = Depends(get_db),
    workspace: Workspace = Depends(require_role("admin")),
    user: User = Depends(get_current_user),
) -> None:
    flow = await _get(db, workspace, flow_id)
    await db.delete(flow)
    await db.commit()
    await record_audit(db, user_id=user.id, action="flow.delete", target=flow_id)


@router.post(
    "/{flow_id}/run",
    response_model=FlowRunOut,
    dependencies=[Depends(rate_limit("chat", lambda: 60))],
)
async def run(
    flow_id: str,
    payload: FlowRunIn,
    db: AsyncSession = Depends(get_db),
    workspace: Workspace = Depends(require_role("member")),
    user: User = Depends(get_current_user),
) -> FlowRunOut:
    flow = await _get(db, workspace, flow_id)
    try:
        return await run_flow(
            db, workspace=workspace, flow=flow, user_id=user.id, payload=payload
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc


async def _get(db: AsyncSession, workspace: Workspace, flow_id: str) -> AgentFlow:
    result = await db.execute(
        select(AgentFlow).where(
            AgentFlow.id == flow_id, AgentFlow.workspace_id == workspace.id
        )
    )
    flow = result.scalar_one_or_none()
    if flow is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "flow not found")
    return flow
