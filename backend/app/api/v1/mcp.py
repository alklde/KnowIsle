from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.mcp_client import mcp_manager
from app.core.deps import require_admin
from app.db.models import McpServer, User
from app.db.session import get_db
from app.schemas.schemas import McpServerIn, McpServerOut
from app.services.audit import record_audit

router = APIRouter(prefix="/mcp", tags=["mcp"])


def _tool_dict(tool) -> dict:
    return {
        "name": tool.name,
        "qualified_name": tool.qualified_name,
        "description": tool.description,
        "input_schema": tool.input_schema,
    }


@router.get("/servers", response_model=list[McpServerOut])
async def list_servers(
    db: AsyncSession = Depends(get_db), _: User = Depends(require_admin)
) -> list[McpServer]:
    result = await db.execute(select(McpServer).order_by(McpServer.created_at.desc()))
    return list(result.scalars())


@router.post("/servers", response_model=McpServerOut, status_code=status.HTTP_201_CREATED)
async def create_server(
    payload: McpServerIn,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_admin),
) -> McpServer:
    existing = await db.execute(select(McpServer).where(McpServer.name == payload.name))
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "MCP server name already exists")
    server = McpServer(**payload.model_dump())
    db.add(server)
    await db.commit()
    await db.refresh(server)
    await record_audit(
        db, user_id=user.id, action="mcp.create", target=server.id, detail={"name": server.name}
    )
    return server


@router.patch("/servers/{server_id}", response_model=McpServerOut)
async def update_server(
    server_id: str,
    payload: McpServerIn,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_admin),
) -> McpServer:
    result = await db.execute(select(McpServer).where(McpServer.id == server_id))
    server = result.scalar_one_or_none()
    if server is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "MCP server not found")
    for key, value in payload.model_dump().items():
        setattr(server, key, value)
    await db.commit()
    await db.refresh(server)
    mcp_manager.invalidate(server.id)
    await record_audit(db, user_id=user.id, action="mcp.update", target=server.id)
    return server


@router.delete("/servers/{server_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_server(
    server_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_admin),
) -> None:
    result = await db.execute(select(McpServer).where(McpServer.id == server_id))
    server = result.scalar_one_or_none()
    if server is not None:
        await db.delete(server)
        await db.commit()
        mcp_manager.invalidate(server_id)
        await record_audit(db, user_id=user.id, action="mcp.delete", target=server_id)


@router.get("/tools")
async def list_all_tools(
    refresh: bool = Query(default=False),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_admin),
) -> list[dict]:
    """按服务器分组列出全部工具，便于前端一次渲染。"""

    result = await db.execute(select(McpServer).order_by(McpServer.name))
    groups: list[dict] = []
    for server in result.scalars():
        tools = await mcp_manager.list_tools(server, refresh=refresh)
        groups.append(
            {
                "server": server.name,
                "server_id": server.id,
                "transport": server.transport,
                "enabled": server.enabled,
                "tools": [_tool_dict(tool) for tool in tools],
            }
        )
    return groups


@router.get("/servers/{server_id}/tools")
async def discover_tools(
    server_id: str,
    refresh: bool = Query(default=True),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_admin),
) -> list[dict]:
    result = await db.execute(select(McpServer).where(McpServer.id == server_id))
    server = result.scalar_one_or_none()
    if server is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "MCP server not found")
    tools = await mcp_manager.list_tools(server, refresh=refresh)
    return [_tool_dict(tool) for tool in tools]


@router.post("/servers/{server_id}/test")
async def test_server(
    server_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_admin),
) -> dict:
    result = await db.execute(select(McpServer).where(McpServer.id == server_id))
    server = result.scalar_one_or_none()
    if server is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "MCP server not found")
    health = await mcp_manager.health(server)
    await record_audit(
        db,
        user_id=user.id,
        action="mcp.test",
        target=server.id,
        detail={"ok": health.get("ok"), "error": health.get("error")},
    )
    return health
